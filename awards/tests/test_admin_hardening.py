"""Editable private-admin regressions: real HTTP paths and synthetic state only."""
from unittest.mock import patch

from django.contrib import admin
from django.contrib.admin.models import LogEntry
from django.core.exceptions import ValidationError
from django.test import RequestFactory, TransactionTestCase, override_settings
from django.utils import timezone

from awards import services
from awards.admin_edits import PrivateEditConflict, guarded_private_admin_save
from awards.models import Category, Edition, FestivalInterest, Nomination, NomineeResponse, Outbox, Result
from .test_review_fixes import ReviewFixture


class EditablePrivateAdminTests(ReviewFixture):
    def festival(self):
        return FestivalInterest.objects.create(edition=self.edition, group_name="Synthetic group",
            contact_name="Synthetic contact", email="festival@example.test", contributions=["music"],
            notes="Synthetic private notes", consent=True, fingerprint="festival-synthetic")

    def festival_data(self, obj):
        return {"edition":obj.edition_id, "group_name":obj.group_name, "contact_name":"Edited contact",
            "email":obj.email, "contributions":"[\"music\"]", "notes":"Edited private notes", "consent":"on", "_save":"Save"}

    def test_http_festival_deletion_cannot_resurrect_private_record_or_audit(self):
        obj = self.festival()
        pk = obj.pk
        response = self.post_interleaved(obj, self.festival_data(obj),
            lambda:FestivalInterest.objects.filter(pk=pk).delete())
        self.assertFalse(FestivalInterest.objects.exists(), "Deleted festival contact must not be reinserted")
        self.assertFalse(LogEntry.objects.exists(), "Refusal must not recreate personal audit rows")
        self.assertEqual(response.status_code, 409)

    def result(self):
        Nomination.objects.filter(pk=self.entry.pk).update(status="complete")
        NomineeResponse.objects.create(nomination=self.entry, completed_at=timezone.now(), publication_consent=True)
        return Result.objects.create(nomination=self.entry, edition=self.edition, category=self.category,
            kind="finalist", name="Synthetic private display", summary="Synthetic private profile", approved=True)

    def result_data(self, result):
        return {"nomination":result.nomination_id, "edition":result.edition_id,
            "category":result.category_id, "kind":result.kind, "name":result.name,
            "summary":"Changed synthetic profile", "quote":"", "approved":"on", "_save":"Save"}

    def post_interleaved(self, obj, data, interleave):
        self.staff()
        model_admin = admin.site._registry[type(obj)]
        original = model_admin.save_model
        reached = []
        def before_save(request, instance, form, change):
            reached.append(True)
            interleave()
            return original(request, instance, form, change)
        with patch.object(model_admin, "save_model", before_save):
            response = self.client.post(f"/manage/awards/{obj._meta.model_name}/{obj.pk}/change/", data)
        self.assertEqual(reached, [True], "POST must reach the real validated admin save path")
        return response

    def test_http_reopened_unapproved_result_rejects_stale_profile_edit(self):
        result = self.result()
        Result.objects.filter(pk=result.pk).update(approved=False)
        data = self.result_data(result)
        data.pop("approved")
        response = self.post_interleaved(result, data,
            lambda:services.renew_private_link(self.entry, reopen=True))
        result.refresh_from_db()
        self.assertEqual(result.summary, "Synthetic private profile")
        self.assertFalse(result.approved)
        self.assertFalse(LogEntry.objects.exists())
        self.assertEqual(response.status_code, 409)

    def test_http_reopen_cannot_restore_stale_result_approval_or_audit(self):
        result = self.result()
        response = self.post_interleaved(result, self.result_data(result),
            lambda:services.renew_private_link(self.entry, reopen=True))
        result.refresh_from_db()
        self.assertFalse(result.approved)
        self.assertEqual(result.summary, "Synthetic private profile")
        self.assertFalse(LogEntry.objects.exists())
        self.assertEqual(response.status_code, 409)
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.status, "nominated")
        response_row = NomineeResponse.objects.get(nomination=self.entry)
        self.assertIsNone(response_row.completed_at)
        self.assertFalse(response_row.publication_consent)

    def test_http_category_edition_drift_rejects_result_save(self):
        result = self.result()
        other = Edition.objects.create(slug="other", label="Other", is_current=False)
        response = self.post_interleaved(result, self.result_data(result),
            lambda:Category.objects.filter(pk=self.category.pk).update(edition=other))
        result.refresh_from_db()
        self.assertEqual(result.summary, "Synthetic private profile")
        self.assertFalse(LogEntry.objects.exists())
        self.assertEqual(response.status_code, 409)

    def test_http_outbox_capture_refusal_does_not_write_personal_audit(self):
        response = self.post_interleaved(self.job,
            {"recipient":"edited@example.test", "custom_subject":"Edited", "custom_body":"Private edit", "_save":"Save"},
            lambda:services.process_outbox())
        self.assertFalse(LogEntry.objects.exists(), "Refused outbox edits must not be audited as changes")
        self.assertEqual(response.status_code, 409)
        self.job.refresh_from_db()
        self.assertEqual(self.job.state, "captured")
        self.assertEqual(self.job.recipient, "nominee@example.test")

    def test_http_stale_bulk_deletion_does_not_recreate_personal_audit(self):
        self.staff()
        result, festival = self.result(), self.festival()
        for obj in (result, festival):
            with self.subTest(model=type(obj).__name__):
                model = type(obj)
                model_admin = admin.site._registry[model]
                original = model_admin.log_deletions
                pk = obj.pk
                def erase_before_log(request, queryset):
                    model.objects.filter(pk=pk).delete()
                    return original(request, queryset)
                with patch.object(model_admin, "log_deletions", erase_before_log):
                    response = self.client.post(f"/manage/awards/{obj._meta.model_name}/", {
                        "action":"delete_selected", "_selected_action":str(pk), "post":"yes"})
                self.assertEqual(response.status_code, 302)
                self.assertFalse(model.objects.filter(pk=pk).exists())
                self.assertFalse(LogEntry.objects.exists(), "Stale bulk delete must not recreate personal audit rows")

    def test_festival_deletion_fences_target_before_purging_audit(self):
        self.assert_deletion_fence(self.festival())

    def test_result_deletion_fences_parent_then_target_before_purging_audit(self):
        self.assert_deletion_fence(self.result(), parent=True)

    def assert_deletion_fence(self, obj, parent=False):
        from django.db import connection
        from awards import signals
        statements = []
        def record(execute, sql, params, many, context):
            statements.append(sql)  # placeholders only; never retain parameter values
            return execute(sql, params, many, context)
        original = signals.purge_private_admin_logs
        def check_fence(instance, **kwargs):
            if type(instance) is type(obj):
                updates = [sql for sql in statements if sql.lstrip().upper().startswith("UPDATE ")]
                target = [i for i,sql in enumerate(updates) if f'"{obj._meta.db_table}"' in sql]
                self.assertTrue(target, "Deletion must acquire a target write fence before audit purge")
                if parent:
                    parents = [i for i,sql in enumerate(updates) if '"awards_nomination"' in sql]
                    self.assertTrue(parents and parents[0] < target[0], "Lock parent before child")
                self.assertTrue(connection.in_atomic_block)
            return original(instance, **kwargs)
        with connection.execute_wrapper(record), patch.object(signals, "purge_private_admin_logs", check_fence):
            obj.delete()

    def test_outbox_edit_fences_parent_before_job_and_audit(self):
        from django.db import connection
        statements = []
        def record(execute, sql, params, many, context):
            statements.append(sql)
            return execute(sql, params, many, context)
        def audit(current):
            updates = [sql for sql in statements if sql.lstrip().upper().startswith("UPDATE ")]
            parents = [i for i,sql in enumerate(updates) if '"awards_nomination"' in sql]
            targets = [i for i,sql in enumerate(updates) if '"awards_outbox"' in sql]
            self.assertTrue(parents and targets and parents[0] < targets[0], "Fence parent then job before mutation/audit")
            self.assertTrue(connection.in_atomic_block)
        with connection.execute_wrapper(record):
            guarded_private_admin_save(self.job, change=True, audit=audit)

    def test_http_outbox_anonymisation_refuses_stale_override_without_audit(self):
        response = self.post_interleaved(self.job,
            {"recipient":"edited@example.test", "custom_subject":"Edited", "custom_body":"Private edit", "_save":"Save"},
            lambda:services.anonymise_nomination(self.entry))
        self.assertEqual(response.status_code, 409)
        self.assertFalse(Outbox.objects.exists())
        self.assertFalse(LogEntry.objects.exists())

    def test_http_nomination_category_drift_rejects_result_save(self):
        result = self.result()
        category = Category.objects.create(edition=self.edition, slug="drift", name="Drift")
        response = self.post_interleaved(result, self.result_data(result),
            lambda:Nomination.objects.filter(pk=self.entry.pk).update(category=category))
        result.refresh_from_db()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(result.summary, "Synthetic private profile")
        self.assertFalse(LogEntry.objects.exists())

    def test_all_private_admin_registrations_use_guarded_or_readonly_boundary(self):
        from awards.admin import GuardedPrivateAdmin, ReadonlyPrivateAdmin
        from awards.models import ConflictFlag, Evidence
        for model in (Result, FestivalInterest, Outbox):
            self.assertIsInstance(admin.site._registry[model], GuardedPrivateAdmin)
        for model in (Nomination, NomineeResponse, Evidence, ConflictFlag):
            self.assertIsInstance(admin.site._registry[model], ReadonlyPrivateAdmin)

    def test_direct_result_quote_permission_is_rechecked_inside_guard(self):
        result = self.result()
        NomineeResponse.objects.filter(nomination=self.entry).update(beneficiary_quote="Synthetic quote", quote_permission=True)
        result.quote = "Synthetic quote"
        NomineeResponse.objects.filter(nomination=self.entry).update(quote_permission=False)
        with self.assertRaises(PrivateEditConflict):
            guarded_private_admin_save(result, change=True, audit=lambda obj:self.fail("No stale quote audit"))
        result.refresh_from_db()
        self.assertEqual(result.quote, "")
        self.assertFalse(LogEntry.objects.exists())

    def test_http_result_anonymisation_cannot_resurrect_private_result_or_audit(self):
        result = self.result()
        response = self.post_interleaved(result, self.result_data(result),
            lambda:services.anonymise_nomination(self.entry))
        self.assertFalse(Result.objects.exists(), "An erased Result must not be reinserted")
        self.assertFalse(LogEntry.objects.exists(), "Refusal must not recreate personal audit rows")
        self.assertEqual(response.status_code, 409)
        self.entry.refresh_from_db()
        self.assertIsNotNone(self.entry.anonymised_at)

    def request(self):
        request = RequestFactory().post("/manage/")
        request.user = self.staff()
        return request

    def test_direct_stale_admin_calls_and_late_audit_hooks_cannot_restore_erased_data(self):
        request = self.request()
        result, festival = self.result(), self.festival()
        services.anonymise_nomination(self.entry)
        FestivalInterest.objects.filter(pk=festival.pk).delete()
        for obj in (result, festival, self.job):
            with self.subTest(model=type(obj).__name__):
                model_admin = admin.site._registry[type(obj)]
                with self.assertRaises(PrivateEditConflict):
                    model_admin.save_model(request, obj, None, True)
                model_admin.log_change(request, obj, "Synthetic stale personal message")
                model_admin.log_addition(request, obj, "Synthetic stale personal message")
                model_admin.log_deletions(request, [obj])
                self.assertFalse(type(obj).objects.filter(pk=obj.pk).exists())
                self.assertFalse(LogEntry.objects.exists())

    def test_direct_reopened_result_edit_is_refused_without_audit(self):
        request = self.request()
        result = self.result()
        services.renew_private_link(self.entry, reopen=True)
        with self.assertRaises(PrivateEditConflict):
            admin.site._registry[Result].save_model(request, result, None, True)
        result.refresh_from_db()
        self.assertFalse(result.approved)
        self.assertFalse(LogEntry.objects.exists())

    def test_http_result_deleted_without_anonymisation_cannot_be_reinserted(self):
        result = self.result()
        pk = result.pk
        response = self.post_interleaved(result, self.result_data(result),
            lambda:Result.objects.filter(pk=pk).delete())
        self.assertEqual(response.status_code, 409)
        self.assertFalse(Result.objects.exists())
        self.assertFalse(LogEntry.objects.exists())

    def test_http_result_parent_deletion_cannot_be_reinserted(self):
        result = self.result()
        response = self.post_interleaved(result, self.result_data(result),
            lambda:Nomination.objects.filter(pk=self.entry.pk).delete())
        self.assertEqual(response.status_code, 409)
        self.assertFalse(Result.objects.exists())
        self.assertFalse(LogEntry.objects.exists())

    def test_http_result_add_rechecks_anonymised_parent(self):
        self.staff()
        result = self.result()
        data = self.result_data(result)
        result.delete()
        model_admin = admin.site._registry[Result]
        original = model_admin.save_model
        reached = []
        def erase_before_create(request, obj, form, change):
            reached.append(change)
            services.anonymise_nomination(self.entry)
            return original(request, obj, form, change)
        with patch.object(model_admin, "save_model", erase_before_create):
            response = self.client.post("/manage/awards/result/add/", data)
        self.assertEqual(reached, [False])
        self.assertEqual(response.status_code, 409)
        self.assertFalse(Result.objects.exists())
        self.assertFalse(LogEntry.objects.exists())

    def test_http_festival_retention_cannot_be_undone_by_stale_edit(self):
        from datetime import date, datetime
        obj = self.festival()
        Edition.objects.filter(pk=self.edition.pk).update(
            retention_policy_confirmed=True, awards_night_date=date(2024,8,31))
        with patch("awards.services.timezone.now",return_value=timezone.make_aware(datetime(2025,2,28,12))):
            response = self.post_interleaved(obj, self.festival_data(obj), services.apply_retention)
        self.assertEqual(response.status_code, 409)
        self.assertFalse(FestivalInterest.objects.exists())
        self.assertFalse(LogEntry.objects.exists())

    def test_http_legitimate_result_create_edit_and_delete_remain_available(self):
        self.staff()
        result = self.result()
        data = self.result_data(result)
        result.delete()
        response = self.client.post("/manage/awards/result/add/", data)
        self.assertEqual(response.status_code, 302)
        result = Result.objects.get()
        self.assertTrue(result.approved)
        self.assertEqual(LogEntry.objects.count(), 1)
        self.assertEqual(LogEntry.objects.get().action_flag, 1)
        response = self.client.post(f"/manage/awards/result/{result.pk}/change/", {**data,"name":"Updated synthetic name"})
        self.assertEqual(response.status_code, 302)
        result.refresh_from_db()
        self.assertEqual(result.name, "Updated synthetic name")
        self.assertEqual(LogEntry.objects.count(), 2, "Exactly one audit per successful mutation")
        self.assertEqual(LogEntry.objects.order_by("pk").last().action_flag, 2)
        response = self.client.post(f"/manage/awards/result/{result.pk}/delete/", {"post":"yes"})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Result.objects.exists())
        self.assertFalse(LogEntry.objects.exists())

    def test_http_legitimate_festival_edit_and_bulk_delete_remain_available(self):
        self.staff()
        obj = self.festival()
        fingerprint, created_at = obj.fingerprint, obj.created_at
        response = self.client.post(f"/manage/awards/festivalinterest/{obj.pk}/change/", self.festival_data(obj))
        self.assertEqual(response.status_code, 302)
        obj.refresh_from_db()
        self.assertEqual(obj.contact_name, "Edited contact")
        self.assertEqual(obj.notes, "Edited private notes")
        self.assertEqual(obj.fingerprint, fingerprint)
        self.assertEqual(obj.created_at, created_at)
        self.assertEqual(LogEntry.objects.count(), 1)
        response = self.client.post("/manage/awards/festivalinterest/", {
            "action":"delete_selected", "_selected_action":str(obj.pk), "post":"yes"})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(FestivalInterest.objects.exists())
        self.assertFalse(LogEntry.objects.exists())

    def test_http_legitimate_outbox_edit_keeps_current_state_and_audits_once(self):
        self.staff()
        response = self.client.post(f"/manage/awards/outbox/{self.job.pk}/change/", {
            "recipient":"edited@example.test", "custom_subject":"Edited", "custom_body":"Edited body", "_save":"Save"})
        self.assertEqual(response.status_code, 302)
        self.job.refresh_from_db()
        self.assertEqual(self.job.recipient, "edited@example.test")
        self.assertEqual(self.job.state, "queued")
        self.assertEqual(self.job.attempts, 0)
        self.assertEqual(LogEntry.objects.count(), 1)

    def test_direct_result_fk_and_fresh_consent_checks_reject_mismatches(self):
        result = self.result()
        original = Result.objects.values().get(pk=result.pk)
        other_edition = Edition.objects.create(slug="different", label="Different", is_current=False)
        other_category = Category.objects.create(edition=self.edition, slug="different", name="Different")
        for field,value in (("edition_id",other_edition.pk), ("category_id",other_category.pk), ("nomination_id",999999)):
            with self.subTest(field=field):
                stale = Result.objects.get(pk=result.pk)
                setattr(stale,field,value)
                with self.assertRaises(PrivateEditConflict):
                    guarded_private_admin_save(stale, change=True, audit=lambda obj:self.fail("No refused mutation audit"))
                self.assertEqual(Result.objects.values().get(pk=result.pk), original)
        NomineeResponse.objects.filter(nomination=self.entry).update(publication_consent=False)
        with self.assertRaises(PrivateEditConflict):
            guarded_private_admin_save(result, change=True, audit=lambda obj:self.fail("No refused approval audit"))

    def test_non_public_result_edit_for_completed_unconsented_entry_remains_available(self):
        result = self.result()
        NomineeResponse.objects.filter(nomination=self.entry).update(publication_consent=False)
        result.approved = False
        result.summary = "Private draft profile"
        guarded_private_admin_save(result, change=True, audit=lambda obj:None)
        result.refresh_from_db()
        self.assertFalse(result.approved)
        self.assertEqual(result.summary, "Private draft profile")

    def test_direct_festival_edits_do_not_overwrite_immutable_fields(self):
        obj = self.festival()
        original = FestivalInterest.objects.values().get(pk=obj.pk)
        obj.fingerprint = "stale-do-not-save"
        obj.created_at = timezone.now()
        obj.contact_name = "Changed contact"
        guarded_private_admin_save(obj, change=True, audit=lambda current:None)
        obj.refresh_from_db()
        self.assertEqual(obj.contact_name, "Changed contact")
        self.assertEqual(obj.fingerprint, original["fingerprint"])
        self.assertEqual(obj.created_at, original["created_at"])

    def test_existing_result_instance_cannot_use_creation_path(self):
        result = self.result()
        with self.assertRaises(PrivateEditConflict):
            guarded_private_admin_save(result, change=False, audit=lambda obj:self.fail("No duplicate creation audit"))
        self.assertEqual(Result.objects.count(), 1)

    def test_zero_row_conditional_update_is_refused_without_insert_or_audit(self):
        from django.db.models.query import QuerySet
        result = self.result()
        original = QuerySet.update
        called = []
        def suppress_update(queryset, **fields):
            if queryset.model is Result and "name" in fields:
                called.append(True)
                return 0
            return original(queryset, **fields)
        with patch.object(QuerySet, "update", suppress_update):
            with self.assertRaises(PrivateEditConflict):
                guarded_private_admin_save(result, change=True, audit=lambda obj:self.fail("No zero-row audit"))
        self.assertEqual(called, [True])
        self.assertEqual(Result.objects.count(), 1)
        self.assertFalse(LogEntry.objects.exists())

    def test_audit_failure_rolls_back_edit_and_personal_log_together(self):
        request = self.request()
        result, festival = self.result(), self.festival()
        for obj in (result, festival, self.job):
            with self.subTest(model=type(obj).__name__):
                model = type(obj)
                original_row = model.objects.values().get(pk=obj.pk)
                field = "name" if model is Result else "contact_name" if model is FestivalInterest else "custom_body"
                setattr(obj,field,"Synthetic failed change")
                original_log = admin.ModelAdmin.log_change
                def log_then_fail(model_admin, request, current, message):
                    original_log(model_admin, request, current, message)
                    raise RuntimeError("Synthetic audit failure")
                with patch.object(admin.ModelAdmin, "log_change", log_then_fail):
                    with self.assertRaises(RuntimeError):
                        admin.site._registry[model].save_model(request, obj, None, True)
                self.assertEqual(model.objects.values().get(pk=obj.pk), original_row)
                self.assertFalse(LogEntry.objects.exists())

    def test_audit_failure_rolls_back_real_result_creation(self):
        request = self.request()
        result = self.result()
        result.delete()
        result.pk = None
        result._state.adding = True
        with patch.object(admin.ModelAdmin, "log_addition", side_effect=RuntimeError("Synthetic audit failure")):
            with self.assertRaises(RuntimeError):
                admin.site._registry[Result].save_model(request, result, None, False)
        self.assertFalse(Result.objects.exists())
        self.assertFalse(LogEntry.objects.exists())

    def test_http_request_failure_rolls_back_result_edit_and_audit(self):
        self.staff()
        result = self.result()
        model_admin = admin.site._registry[Result]
        with patch.object(model_admin, "response_change", side_effect=RuntimeError("Synthetic response failure")):
            with self.assertLogs("django.request", level="ERROR"):
                with self.assertRaises(RuntimeError):
                    self.client.post(f"/manage/awards/result/{result.pk}/change/", self.result_data(result))
        result.refresh_from_db()
        self.assertEqual(result.summary, "Synthetic private profile")
        self.assertFalse(LogEntry.objects.exists())


@override_settings(DEBUG=True, EMAIL_TRANSPORT="capture")
class PrivateAdminTransactionTests(TransactionTestCase):
    def setUp(self):
        ReviewFixture.setUp(self)

    def request(self):
        return EditablePrivateAdminTests.request(self)

    def staff(self):
        return ReviewFixture.staff(self)

    def test_sql_commit_failure_rolls_back_result_edit_and_audit(self):
        from django.db import connection, OperationalError
        request = self.request()
        result = EditablePrivateAdminTests.result(self)
        result.name = "Uncommitted synthetic name"
        with patch.object(connection, "commit", side_effect=OperationalError("Synthetic commit failure")):
            with self.assertRaises(OperationalError):
                admin.site._registry[Result].save_model(request, result, None, True)
        result.refresh_from_db()
        self.assertEqual(result.name, "Synthetic private display")
        self.assertFalse(LogEntry.objects.exists())

    def test_actual_commit_then_deletion_removes_both_record_and_personal_audit(self):
        request = self.request()
        result = EditablePrivateAdminTests.result(self)
        festival = EditablePrivateAdminTests.festival(self)
        for obj in (result, festival):
            admin.site._registry[type(obj)].save_model(request, obj, None, True)
        self.assertEqual(LogEntry.objects.count(), 2)
        result.delete()
        festival.delete()
        self.assertFalse(Result.objects.exists())
        self.assertFalse(FestivalInterest.objects.exists())
        self.assertFalse(LogEntry.objects.exists())

    def test_competing_festival_delete_cannot_purge_before_edit_audit_unlock(self):
        self.competing_delete(EditablePrivateAdminTests.festival(self), anonymise=False)

    def test_competing_result_anonymisation_cannot_leave_result_or_audit(self):
        self.competing_delete(EditablePrivateAdminTests.result(self), anonymise=True)

    def competing_delete(self, obj, *, anonymise):
        from concurrent.futures import ThreadPoolExecutor
        import threading
        from django.db import connections, OperationalError, connection
        from awards import signals
        request = self.request()
        model, pk = type(obj), obj.pk
        ready, deleting, release = threading.Event(), threading.Event(), threading.Event()
        original_purge = signals.purge_private_admin_logs
        def check_purge(instance, **kwargs):
            if type(instance) is model:
                self.assertTrue(release.is_set(), "Deletion must not purge while edit holds mutation/audit fence")
            return original_purge(instance, **kwargs)
        def edit():
            try:
                stale = model.objects.get(pk=pk)
                def audit(current):
                    ready.set()
                    if not release.wait(10):
                        raise RuntimeError("Synthetic race rendezvous timeout")
                    admin.ModelAdmin.log_change(admin.site._registry[model], request, current, [])
                guarded_private_admin_save(stale, change=True, audit=audit)
                return "saved"
            finally:
                connections["default"].close()
        def delete():
            try:
                def signal_fence(execute, sql, params, many, context):
                    if sql.lstrip().upper().startswith("UPDATE "):
                        deleting.set()
                    return execute(sql, params, many, context)
                with connection.execute_wrapper(signal_fence):
                    if anonymise:
                        services.anonymise_nomination(Nomination.objects.get(pk=self.entry.pk))
                    else:
                        model.objects.filter(pk=pk).delete()
                return "deleted"
            except OperationalError:
                if connection.vendor != "sqlite":
                    raise
                # Shared-cache SQLite can reject the collector's first SELECT,
                # before it reaches the UPDATE rendezvous. This is fail-closed.
                deleting.set()
                return "sqlite lock rejected"
            finally:
                connections["default"].close()
        with patch.object(signals, "purge_private_admin_logs", check_purge):
            with ThreadPoolExecutor(max_workers=2) as executor:
                editing = executor.submit(edit)
                self.assertTrue(ready.wait(10), "Editor must reach the fenced audit boundary")
                deletion = executor.submit(delete)
                self.assertTrue(deleting.wait(10))
                release.set()
                outcomes = [editing.result(timeout=15), deletion.result(timeout=15)]
        self.assertEqual(outcomes[0], "saved")
        self.assertIn(outcomes[1], {"deleted", "sqlite lock rejected"})
        if outcomes[1] == "sqlite lock rejected":
            self.assertTrue(model.objects.filter(pk=pk).exists())
            self.assertEqual(LogEntry.objects.count(), 1)
            if anonymise:
                services.anonymise_nomination(self.entry)
            else:
                model.objects.filter(pk=pk).delete()
        self.assertFalse(model.objects.filter(pk=pk).exists())
        self.assertFalse(LogEntry.objects.exists())
        print("Private admin competing", model.__name__, "outcomes:", outcomes)
