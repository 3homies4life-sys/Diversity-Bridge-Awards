"""Bounded second-review regressions; synthetic DB and temporary private files."""
from pathlib import Path
from unittest.mock import patch

from django.contrib import admin
from django.contrib.admin.models import LogEntry
from django.core.exceptions import ValidationError
from django.test import RequestFactory, TransactionTestCase, override_settings
from django.utils import timezone

from awards import services
from awards.models import ConflictFlag, Evidence, Nomination, NomineeResponse, Outbox, Result, SiteContent
from .test_review_fixes import ReviewFixture


class ReadonlyPrivateAdminTests(ReviewFixture):
    def records(self):
        user = self.staff()
        self.entry.nominee_organisation = "Synthetic organisation"
        self.entry.nominator_relationship = "Synthetic relationship"
        self.entry.save()
        response = NomineeResponse.objects.create(nomination=self.entry, answers={"private":"answer"})
        evidence = Evidence.objects.create(nomination=self.entry, file="entries/1/synthetic.pdf", original_name="Synthetic private file", content_type="application/pdf")
        conflict = ConflictFlag.objects.create(nomination=self.entry, judge=user, note="Synthetic private note")
        return user, [Nomination.objects.get(pk=self.entry.pk), response, evidence, conflict]

    def assert_erased(self):
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.nominee_name, "[Deleted]")
        self.assertEqual(self.entry.nominee_organisation, "")
        self.assertEqual(self.entry.nominator_relationship, "")
        self.assertIsNone(self.entry.token_digest)
        self.assertIsNotNone(self.entry.anonymised_at)
        for model in (NomineeResponse, Evidence, ConflictFlag, Outbox):
            self.assertFalse(model.objects.exists(), model.__name__)
        self.assertFalse(LogEntry.objects.exists())

    def test_direct_stale_saves_cannot_restore_anonymised_private_rows(self):
        user, stale = self.records()
        request = RequestFactory().post("/manage/")
        request.user = user
        services.anonymise_nomination(self.entry)
        for obj in stale:
            with self.subTest(model=type(obj).__name__):
                admin.site._registry[type(obj)].save_model(request, obj, None, True)
                self.assert_erased()

    def test_direct_stale_nomination_save_cannot_restore_revoked_capability(self):
        user = self.staff()
        stale = Nomination.objects.get(pk=self.entry.pk)
        request = RequestFactory().post("/manage/")
        request.user = user
        services.renew_private_link(self.entry)
        current = Nomination.objects.values().get(pk=self.entry.pk)
        admin.site._registry[Nomination].save_model(request, stale, None, True)
        self.assertTrue(Nomination.objects.values().get(pk=self.entry.pk) == current, "Current nomination fields must remain unchanged")

    def test_http_post_interleavings_cannot_restore_private_rows_or_audit_payloads(self):
        # Every POST reaches the real admin ModelForm/save/log path. Erasure is
        # interleaved immediately before its ordinary save, not before lookup.
        user, records = self.records()
        for obj in records:
            with self.subTest(model=type(obj).__name__):
                # Restore synthetic rows only for the next independent scenario.
                if obj is not records[0]:
                    self.entry.anonymised_at = None
                    self.entry.save(update_fields=["anonymised_at"])
                    obj.pk = None
                    obj._state.adding = True
                    obj.save()
                model_admin = admin.site._registry[type(obj)]
                original = model_admin.save_model
                def erase_before_save(request, instance, form, change):
                    services.anonymise_nomination(self.entry)
                    original(request, instance, form, change)
                with patch.object(model_admin, "save_model", erase_before_save):
                    result = self.client.post(f"/manage/awards/{obj._meta.model_name}/{obj.pk}/change/", {"_save":"Save"})
                self.assertEqual(result.status_code, 302)
                self.assert_erased()

    def test_http_post_cannot_restore_rotated_token(self):
        self.staff()
        model_admin = admin.site._registry[Nomination]
        original = model_admin.save_model
        current = {}
        def renew_before_save(request, instance, form, change):
            services.renew_private_link(self.entry)
            current.update(Nomination.objects.values().get(pk=self.entry.pk))
            original(request, instance, form, change)
        with patch.object(model_admin, "save_model", renew_before_save):
            result = self.client.post(f"/manage/awards/nomination/{self.entry.pk}/change/", {"_save":"Save"})
        self.assertEqual(result.status_code, 302)
        self.assertTrue(Nomination.objects.values().get(pk=self.entry.pk) == current, "Current nomination fields must remain unchanged")

    def test_service_backed_admin_action_still_transitions_completed_entry(self):
        self.staff()
        self.save_response(self.data, final=True)
        response = self.client.post("/manage/awards/nomination/", {"action":"shortlist", "_selected_action":str(self.entry.pk)})
        self.assertEqual(response.status_code, 302)
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.status, "shortlisted")


class CaptureOrphanTests(ReviewFixture):
    def capture(self, pk=None):
        return self.root / "captures" / f"outbox-{pk or self.job.pk}.eml"

    def test_finalisation_exception_removes_untracked_private_capture(self):
        from django.db.models.query import QuerySet
        original = QuerySet.update
        def fail_finalisation(queryset, **fields):
            if queryset.model is Outbox and fields.get("state") == "captured":
                raise RuntimeError("Synthetic finalisation failure")
            return original(queryset, **fields)
        with patch.object(QuerySet, "update", fail_finalisation):
            self.assertEqual(services.process_outbox(), 0)
        self.job.refresh_from_db()
        self.assertEqual(self.job.state, "failed")
        self.assertEqual(self.job.capture_path, "")
        self.assertFalse(self.capture().exists())

    def test_zero_row_finalisation_removes_untracked_private_capture(self):
        from django.db.models.query import QuerySet
        original = QuerySet.update
        def lose_finalisation(queryset, **fields):
            if queryset.model is Outbox and fields.get("state") == "captured":
                return 0
            return original(queryset, **fields)
        with patch.object(QuerySet, "update", lose_finalisation):
            self.assertEqual(services.process_outbox(), 0)
        self.assertFalse(self.capture().exists())

    def test_partial_capture_write_is_removed_on_failure(self):
        original = Path.write_bytes
        def partial_write(path, payload):
            if path.name == self.capture().name:
                original(path, payload[:20])
                raise OSError("Synthetic interrupted write")
            return original(path, payload)
        with patch.object(Path, "write_bytes", partial_write):
            self.assertEqual(services.process_outbox(), 0)
        self.assertFalse(self.capture().exists())

    def test_anonymisation_removes_deterministic_capture_even_when_path_is_blank(self):
        self.capture().parent.mkdir(parents=True)
        self.capture().write_bytes(b"Synthetic untracked private payload")
        with self.captureOnCommitCallbacks(execute=True):
            services.anonymise_nomination(self.entry)
        self.assertFalse(self.capture().exists())

    def test_capture_deletion_is_commit_safe_on_outer_rollback(self):
        from django.db import transaction
        services.process_outbox()
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                Outbox.objects.filter(pk=self.job.pk).delete()
                raise RuntimeError("Synthetic outer rollback")
        self.assertTrue(Outbox.objects.filter(pk=self.job.pk, state="captured").exists())
        self.assertTrue(self.capture().exists())

    def test_outer_rollback_capture_is_reconciled_without_removing_live_capture(self):
        from django.db import transaction
        from django.core.management import call_command
        services.process_outbox()
        live = self.capture()
        other = services.queue("nominator_receipt", "other@example.test", "rollback:receipt", {}, self.entry)
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                services.process_outbox()
                raise RuntimeError("Synthetic outer rollback")
        self.assertTrue(self.capture(other.pk).exists())
        call_command("reconcile_private_captures", min_age_seconds=0, verbosity=0)
        self.assertFalse(self.capture(other.pk).exists())
        self.assertTrue(live.exists())

    def test_worker_reconciles_aged_crash_capture_and_preserves_recent_or_live_files(self):
        import os
        from django.core.management import call_command
        services.process_outbox()
        live = self.capture()
        os.utime(live, (0, 0))
        orphan = self.capture(999999)
        orphan.write_bytes(b"Synthetic crash payload")
        os.utime(orphan, (0, 0))
        recent = self.capture(999998)
        recent.write_bytes(b"Synthetic recent payload")
        unrelated = live.parent / "not-a-capture.txt"
        unrelated.write_bytes(b"Unrelated")
        call_command("process_outbox", verbosity=0)
        self.assertFalse(orphan.exists())
        self.assertTrue(live.exists())
        self.assertTrue(recent.exists())
        self.assertTrue(unrelated.exists())


class EvidenceDeleteCommitTests(ReviewFixture):
    def item(self):
        self.legacy_files([self.pdf()])
        return Evidence.objects.get()

    def test_default_model_delete_preserves_file_if_database_delete_rolls_back(self):
        from django.db import transaction
        item = self.item()
        pk, path = item.pk, Path(item.file.path)
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                item.delete()
                raise RuntimeError("Synthetic delete rollback")
        self.assertTrue(Evidence.objects.filter(pk=pk).exists())
        self.assertTrue(path.exists())

    def test_default_queryset_delete_unlinks_only_after_commit(self):
        item = self.item()
        path = Path(item.file.path)
        with self.captureOnCommitCallbacks(execute=True):
            Evidence.objects.filter(pk=item.pk).delete()
            self.assertTrue(path.exists(), "File must survive until SQL commit")
        self.assertFalse(path.exists())

    def test_http_default_admin_delete_preserves_file_when_request_rolls_back(self):
        self.staff()
        item = self.item()
        pk, path = item.pk, Path(item.file.path)
        model_admin = admin.site._registry[Evidence]
        original = model_admin.delete_model
        def delete_then_fail(request, obj):
            original(request, obj)
            raise RuntimeError("Synthetic request rollback")
        with patch.object(model_admin, "delete_model", delete_then_fail):
            with self.assertLogs("django.request", level="ERROR"):
                with self.assertRaises(RuntimeError):
                    self.client.post(f"/manage/awards/evidence/{pk}/delete/", {"post":"yes"})
        self.assertTrue(Evidence.objects.filter(pk=pk).exists())
        self.assertTrue(path.exists())

    def test_http_default_admin_bulk_delete_is_commit_deferred(self):
        self.staff()
        item = self.item()
        path = Path(item.file.path)
        with self.captureOnCommitCallbacks(execute=True):
            result = self.client.post("/manage/awards/evidence/", {
                "action":"delete_selected", "_selected_action":str(item.pk), "post":"yes"})
            self.assertEqual(result.status_code, 302)
            self.assertFalse(Evidence.objects.exists())
            self.assertTrue(path.exists())
        self.assertFalse(path.exists())

    def test_postcommit_unlink_failure_is_robust_and_reconciliation_can_retry(self):
        item = self.item()
        path = Path(item.file.path)
        storage = Evidence._meta.get_field("file").storage
        with self.assertLogs("django", level="ERROR"):
            with patch.object(storage, "delete", side_effect=OSError("Synthetic unlink failure")):
                with self.captureOnCommitCallbacks(execute=True):
                    item.delete()
        self.assertFalse(Evidence.objects.exists())
        self.assertTrue(path.exists())
        from awards.uploads import reconcile_private_uploads
        reconcile_private_uploads(0)
        self.assertFalse(path.exists())


class FreshResultApprovalTests(ReviewFixture):
    def candidate(self):
        Nomination.objects.filter(pk=self.entry.pk).update(status="complete")
        NomineeResponse.objects.create(nomination=self.entry, completed_at=timezone.now(), publication_consent=True)
        stale = Nomination.objects.select_related("response").get(pk=self.entry.pk)
        return Result(nomination=stale, edition=self.edition, category=self.category,
            kind="finalist", name="Synthetic approved name", approved=True)

    def test_fresh_incomplete_response_rejects_cached_completed_approval(self):
        result = self.candidate()
        NomineeResponse.objects.filter(nomination=self.entry).update(completed_at=None)
        with self.assertRaises(ValidationError):
            result.clean()

    def test_fresh_nomination_status_rejects_cached_completed_approval(self):
        result = self.candidate()
        for status in ("nominated", "declined"):
            with self.subTest(status=status):
                Nomination.objects.filter(pk=self.entry.pk).update(status=status)
                with self.assertRaises(ValidationError):
                    result.clean()

    def test_fresh_withdrawn_consent_or_erasure_rejects_cached_approval(self):
        result = self.candidate()
        NomineeResponse.objects.filter(nomination=self.entry).update(publication_consent=False)
        with self.assertRaises(ValidationError):
            result.clean()
        NomineeResponse.objects.filter(nomination=self.entry).update(publication_consent=True)
        Nomination.objects.filter(pk=self.entry.pk).update(anonymised_at=timezone.now())
        with self.assertRaises(ValidationError):
            result.clean()

    def test_current_completed_consented_response_is_still_approvable(self):
        result = self.candidate()
        result.clean()
        result.nomination.status = "nominated"  # stale cache must not veto fresh valid data
        result.nomination.response.completed_at = None
        result.clean()


class WelcomeLanguagesValidationTests(ReviewFixture):
    def test_empty_optional_editor_field_saves_as_empty_list(self):
        from awards.admin import SiteContentEditor
        for empty in ("", "null", "[]"):
            with self.subTest(empty=empty):
                form = SiteContentEditor({"brand_name":"Synthetic site", "welcome_languages":empty})
                self.assertTrue(form.is_valid(), form.errors.as_json())
                self.assertEqual(form.cleaned_data["welcome_languages"], [])
                site = form.save()
                site.refresh_from_db()
                self.assertEqual(site.welcome_languages, [])

    def test_invalid_shapes_are_editor_field_errors_not_render_failures(self):
        import json
        from awards.admin import SiteContentEditor
        for value in ({"en":"Welcome"}, "Welcome", ["en"], [["en"]], [["en","Welcome","extra"]], [["en",2]], [[None,"Welcome"]], [["", "Welcome"]], [["en", "  "]], False, 0):
            with self.subTest(value=value):
                form = SiteContentEditor({"brand_name":"Synthetic site", "welcome_languages":json.dumps(value)})
                self.assertFalse(form.is_valid())
                self.assertIn("welcome_languages", form.errors)

    def test_model_clean_normalises_none_and_rejects_malformed_pairs(self):
        site = SiteContent(welcome_languages=None)
        site.full_clean()
        self.assertEqual(site.welcome_languages, [])
        site.welcome_languages = [["en"]]
        with self.assertRaises(ValidationError) as caught:
            site.full_clean()
        self.assertIn("welcome_languages", caught.exception.message_dict)

    def test_http_admin_clear_saves_and_malformed_json_returns_field_error(self):
        self.staff()
        site = SiteContent.objects.create(brand_name="Synthetic site", welcome_languages=[["gd","Fàilte"]])
        url = f"/manage/awards/sitecontent/{site.pk}/change/"
        response = self.client.post(url, {"brand_name":"Synthetic site", "welcome_languages":"", "_save":"Save"})
        self.assertEqual(response.status_code, 302)
        site.refresh_from_db()
        self.assertEqual(site.welcome_languages, [])
        response = self.client.post(url, {"brand_name":"Synthetic site", "welcome_languages":"[[\"en\"]]", "_save":"Save"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("welcome_languages", response.context["adminform"].form.errors)
        site.refresh_from_db()
        self.assertEqual(site.welcome_languages, [])

    def test_valid_language_word_pairs_save_and_render(self):
        import json
        from awards.admin import SiteContentEditor
        languages = [["gd","Fàilte"], ["pl","Witamy"]]
        form = SiteContentEditor({"brand_name":"Synthetic site", "welcome_languages":json.dumps(languages)})
        self.assertTrue(form.is_valid(), form.errors.as_json())
        site = form.save()
        site.refresh_from_db()
        self.assertEqual(site.welcome_languages, languages)
        self.assertContains(self.client.get("/"), "Fàilte")


@override_settings(DEBUG=True, EMAIL_TRANSPORT="capture")
class StorageCommitBoundaryTests(TransactionTestCase):
    def setUp(self):
        ReviewFixture.setUp(self)

    def test_sql_commit_failure_removes_capture_and_rolls_back_job(self):
        from django.db import connection, OperationalError
        with patch.object(connection, "commit", side_effect=OperationalError("Synthetic SQL commit failure")):
            with self.assertRaises(OperationalError):
                services.process_outbox()
        self.job.refresh_from_db()
        self.assertEqual(self.job.state, "queued")
        self.assertEqual(self.job.capture_path, "")
        self.assertFalse((self.root / "captures" / f"outbox-{self.job.pk}.eml").exists())

    def test_evidence_and_capture_deletions_run_after_actual_commit(self):
        from django.db import transaction
        ReviewFixture.store_legacy(self.entry, [ReviewFixture.pdf(self)])
        item = Evidence.objects.get()
        file = Path(item.file.path)
        services.process_outbox()
        capture = self.root / "captures" / f"outbox-{self.job.pk}.eml"
        with transaction.atomic():
            item.delete()
            Outbox.objects.filter(pk=self.job.pk).delete()
            self.assertTrue(file.exists())
            self.assertTrue(capture.exists())
        self.assertFalse(file.exists())
        self.assertFalse(capture.exists())
