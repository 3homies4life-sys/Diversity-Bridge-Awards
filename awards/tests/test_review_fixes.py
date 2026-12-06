"""Independent review regressions: isolated DB, files and synthetic identities."""
import hashlib
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, TransactionTestCase, RequestFactory, override_settings
from django.utils import timezone

from awards import services
from awards.models import Category, Edition, Evidence, Nomination, Outbox
from .utils import TEMPLATE_SETTINGS, TEST_TEMP_DIR


@override_settings(TEMPLATES=TEMPLATE_SETTINGS, DEBUG=True, EMAIL_TRANSPORT="capture")
class ReviewFixture(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=TEST_TEMP_DIR)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        env = override_settings(MEDIA_ROOT=self.root / "private", VAR_DIR=self.root)
        env.enable()
        self.addCleanup(env.disable)
        self.edition = Edition.objects.create(slug="review", label="Review", allow_uploads=True,
            response_deadline=timezone.now() + timedelta(days=2),
            reminders_confirmed=True, reminder_offsets=[3])
        self.category = Category.objects.create(edition=self.edition, slug="review", name="Review",
            judging_questions=["One?", "Two?", "Three?"])
        self.token = "s" * 43
        self.entry = Nomination.objects.create(edition=self.edition, category=self.category,
            nominee_name="Synthetic nominee", nominee_email="nominee@example.test",
            nominator_name="Synthetic nominator", nominator_email="nominator@example.test",
            fingerprint="f" * 64, token_digest=hashlib.sha256(self.token.encode()).hexdigest(),
            token_expires_at=timezone.now() + timedelta(days=2), question_snapshot=self.category.judging_questions)
        self.url = f"/nominee/{self.token}/"
        self.job = services.queue("nominee_invitation", self.entry.nominee_email, "review:invite",
            services.mail_context(self.entry, self.token), self.entry)
        self.data = dict(what_changed="Change", who_benefited="People", how_known="Evidence", will_last="Plans",
            category_0="One", category_1="Two", category_2="Three", beneficiary_quote="", quote_permission=False,
            contact_permission=True, accuracy_consent=True, publication_consent=False, evidence_links=[])

    @staticmethod
    def store_legacy(entry, uploads, *, remove=None, after_store=None):
        """Exercise retained internal storage, never the links-only public intake.

        Keep the batch outside SQL atomic: failures must unwind both rows and
        newly published bytes; existing-file deletion remains commit deferred.
        This API has no aggregate count policy (public file intake is retired).
        """
        from django.db import transaction
        from awards.uploads import private_upload_batch, delete_private_evidence
        with private_upload_batch() as store:
            with transaction.atomic():
                current = services._locked_nomination(entry.pk)
                if remove is not None:
                    delete_private_evidence(Evidence.objects.filter(nomination=current, pk__in=remove))
                items = [store(current, upload) for upload in uploads]
                if after_store is not None:
                    after_store()
                return items

    def legacy_files(self, uploads, **kwargs):
        return ReviewFixture.store_legacy(self.entry, uploads, **kwargs)

    def staff(self):
        user = get_user_model().objects.create_superuser(username="review-staff", email="staff@example.test")
        self.client.force_login(user)
        return user

    def pdf(self, name="proof.pdf"):
        return SimpleUploadedFile(name, b"%PDF-1.4\n1 0 obj <<>> endobj\n%%EOF", content_type="application/pdf")

    def save_response(self, data, final=False):
        return services.save_response(self.entry,data,final=final,token=self.token)


class StaleOutboxTests(ReviewFixture):
    def test_stale_model_save_cannot_restore_captured_state(self):
        stale = Outbox.objects.get(pk=self.job.pk)
        services.process_outbox()
        with self.assertRaises(ValidationError):
            stale.save()
        self.job.refresh_from_db()
        self.assertEqual(self.job.state, "captured")
        self.assertEqual(services.process_outbox(), 0)

    def test_stale_model_save_cannot_resurrect_deleted_payload(self):
        stale = Outbox.objects.get(pk=self.job.pk)
        services.anonymise_nomination(self.entry)
        with self.assertRaises(ValidationError):
            stale.save()
        self.assertFalse(Outbox.objects.exists())

    def test_http_stale_edit_cannot_resend_after_capture(self):
        self.staff()
        from awards.forms import OutboxEditForm
        original = OutboxEditForm.is_valid
        def capture_during_validation(form):
            valid = original(form)
            services.process_outbox()
            return valid
        with patch.object(OutboxEditForm, "is_valid", capture_during_validation):
            response = self.client.post(f"/staff/outbox/{self.job.pk}/", {
                "action":"edit", "recipient":"changed@example.test", "custom_subject":"Changed", "custom_body":"Changed"})
        self.assertEqual(response.status_code, 409)
        self.job.refresh_from_db()
        self.assertEqual(self.job.state, "captured")
        self.assertEqual(self.job.recipient, "nominee@example.test")
        self.assertEqual(services.process_outbox(), 0)

    def test_http_stale_retry_cannot_resurrect_deleted_payload(self):
        self.staff()
        Outbox.objects.filter(pk=self.job.pk).update(state="failed")
        from awards import views
        original = views.get_object_or_404
        def delete_after_lookup(*args, **kwargs):
            result = original(*args, **kwargs)
            if args[0] is Outbox:
                services.anonymise_nomination(self.entry)
            return result
        with patch.object(views, "get_object_or_404", delete_after_lookup):
            response = self.client.post(f"/staff/outbox/{self.job.pk}/", {"action":"retry"})
        self.assertEqual(response.status_code, 409)
        self.assertFalse(Outbox.objects.exists())

    def test_admin_stale_save_does_not_resurrect_deleted_payload(self):
        request = RequestFactory().post("/manage/")
        request.user = self.staff()
        stale = Outbox.objects.get(pk=self.job.pk)
        stale.custom_body = "Private payload"
        services.anonymise_nomination(self.entry)
        # The common private-admin editor now explicitly rejects stale direct
        # calls as ValidationError; retain the original no-resurrection assertion.
        with self.assertRaises(ValidationError):
            admin.site._registry[Outbox].save_model(request, stale, None, True)
        self.assertFalse(Outbox.objects.exists())


class UploadCleanupTests(ReviewFixture):
    def stored_files(self):
        return [p for p in (self.root / "private").rglob("*") if p.is_file()]

    def test_storage_write_is_cleaned_when_later_queue_step_rolls_back(self):
        data = {**self.data, "evidence_files":[self.pdf()]}
        def queue_after_write():
            self.assertEqual(Evidence.objects.count(), 1)
            self.assertEqual(len(self.stored_files()), 1)
            self.save_response(self.data, final=True)
        with patch.object(services, "queue", side_effect=RuntimeError("synthetic queue failure")) as queue:
            with self.assertRaisesMessage(RuntimeError, "synthetic queue failure"):
                self.legacy_files(data["evidence_files"], after_store=queue_after_write)
        queue.assert_called_once()
        self.assertFalse(Evidence.objects.exists())
        self.assertEqual(self.stored_files(), [])

    def test_worker_reconciles_aged_crash_orphans(self):
        import os
        from django.core.management import call_command
        directory=self.root/"private"/"entries"/str(self.entry.pk)
        directory.mkdir(parents=True)
        orphan=directory/"crash.pdf"
        orphan.write_bytes(b"orphaned private payload")
        os.utime(orphan,(0,0))
        call_command("process_outbox",verbosity=0)
        self.assertFalse(orphan.exists())

    def test_failed_replacement_preserves_preexisting_evidence_file(self):
        self.legacy_files([self.pdf("original.pdf")])
        item=Evidence.objects.get()
        data={**self.data,"remove_evidence":Evidence.objects.filter(pk=item.pk),"evidence_files":[self.pdf("replacement.pdf")]}
        with patch.object(services,"queue",side_effect=RuntimeError("queue rollback")):
            with self.assertRaises(RuntimeError):
                self.legacy_files(data["evidence_files"], remove=[item.pk],
                    after_store=lambda: self.save_response(self.data, final=True))
        self.assertTrue(Evidence.objects.filter(pk=item.pk).exists())
        self.assertTrue(Path(item.file.path).exists())
        self.assertEqual(self.stored_files(),[Path(item.file.path)])

    def test_anonymise_removes_untracked_nomination_directory(self):
        directory = self.root / "private" / "entries" / str(self.entry.pk)
        directory.mkdir(parents=True)
        (directory / "untracked.pdf").write_bytes(b"private orphan")
        with self.captureOnCommitCallbacks(execute=True):
            services.anonymise_nomination(self.entry)
        self.assertFalse(directory.exists())

    def test_outer_rollback_orphans_are_reconciled_without_deleting_live_files(self):
        from django.db import transaction
        from django.core.management import call_command
        with self.captureOnCommitCallbacks(execute=True):
            self.legacy_files([self.pdf("live.pdf")])
        live = Evidence.objects.get().file.path
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                self.legacy_files([self.pdf("rollback.pdf")])
                raise RuntimeError("outer rollback")
        call_command("reconcile_private_uploads", min_age_seconds=0, verbosity=0)
        self.assertTrue(Path(live).exists())
        self.assertEqual(self.stored_files(), [Path(live)])

    def test_reconciliation_removes_crash_staging_without_touching_live_evidence(self):
        from django.core.management import call_command
        self.legacy_files([self.pdf()])
        evidence = Evidence.objects.get()
        staging = self.root / "private" / ".staging" / "entries" / str(self.entry.pk)
        staging.mkdir(parents=True, exist_ok=True)
        (staging / "interrupted.part").write_bytes(b"incomplete private upload")
        call_command("reconcile_private_uploads", min_age_seconds=0, verbosity=0)
        self.assertTrue(Path(evidence.file.path).exists())
        self.assertEqual(self.stored_files(), [Path(evidence.file.path)])


class FreshCapabilityTests(ReviewFixture):
    def post_after_authorisation(self, change, payload):
        from awards import views
        original = views.entry_for_token
        def interleave(token):
            stale = original(token)
            change()
            return stale
        with patch.object(views, "entry_for_token", interleave):
            response = self.client.post(self.url, payload)
        self.assertEqual(response.status_code, 404)
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.status, "nominated")
        self.assertFalse(hasattr(self.entry, "response"))
        self.assertFalse(Outbox.objects.filter(kind__in=["decline_note", "response_receipt"]).exists())
        self.assertFalse(Evidence.objects.exists())

    def test_http_draft_revalidates_token_after_renewal_interleaving(self):
        self.post_after_authorisation(lambda:services.renew_private_link(self.entry),
            {"action":"draft", "what_changed":"Revoked token answer"})

    def test_http_completion_revalidates_current_expiry(self):
        self.post_after_authorisation(lambda:Nomination.objects.filter(pk=self.entry.pk).update(token_expires_at=timezone.now()-timedelta(seconds=1)),
            {**self.data, "action":"complete", "contact_permission":"on", "accuracy_consent":"on"})

    def test_http_decline_revalidates_deadline_from_fresh_edition(self):
        self.post_after_authorisation(lambda:Edition.objects.filter(pk=self.edition.pk).update(response_deadline=timezone.now()-timedelta(seconds=1)),
            {"action":"decline", "confirm_decline":"on"})

    def test_http_decline_revalidates_rotated_digest(self):
        self.post_after_authorisation(lambda:services.renew_private_link(self.entry),
            {"action":"decline", "confirm_decline":"on"})

    def test_http_draft_revalidates_deleted_entry(self):
        from awards import views
        original = views.entry_for_token
        def interleave(token):
            stale = original(token)
            services.anonymise_nomination(self.entry)
            return stale
        with patch.object(views, "entry_for_token", interleave):
            response = self.client.post(self.url, {"action":"draft", "what_changed":"Must not return success"})
        self.assertEqual(response.status_code, 404)


class LifecycleJobTests(ReviewFixture):
    def test_completion_cancels_pending_unfinished_reminder(self):
        self.assertEqual(services.schedule_reminders(),1)
        self.save_response(self.data,final=True)
        self.assertFalse(Outbox.objects.filter(kind="reminder",state__in=["queued","failed"]).exists())

    def test_worker_discards_delayed_reminder_after_completion(self):
        services.schedule_reminders()
        reminder=Outbox.objects.get(kind="reminder")
        # Reproduce a job inserted by a scheduler that had read unfinished state.
        from awards.models import NomineeResponse
        NomineeResponse.objects.create(nomination=self.entry,completed_at=timezone.now())
        Nomination.objects.filter(pk=self.entry.pk).update(status="complete")
        services.process_outbox()
        self.assertFalse(Outbox.objects.filter(pk=reminder.pk).exists())
        self.assertFalse((self.root/"captures"/f"outbox-{reminder.pk}.eml").exists())

    def test_status_rollback_cancels_pending_finalist_news(self):
        self.save_response(self.data,final=True)
        services.transition_status(self.entry,"shortlisted")
        services.transition_status(self.entry,"finalist")
        services.transition_status(self.entry,"shortlisted")
        self.assertFalse(Outbox.objects.filter(kind="finalist_news",state__in=["queued","failed"]).exists())

    def test_worker_rechecks_finalist_status_immediately_before_capture(self):
        self.save_response(self.data,final=True)
        services.transition_status(self.entry,"shortlisted")
        services.transition_status(self.entry,"finalist")
        news=Outbox.objects.get(kind="finalist_news")
        from awards import mailing
        original=mailing.render_email
        def reverse_during_render(template,context):
            result=original(template,context)
            if template.key=="finalist_news":
                Nomination.objects.filter(pk=self.entry.pk).update(status="shortlisted")
            return result
        with patch.object(mailing,"render_email",reverse_during_render):
            services.process_outbox()
        self.assertFalse(Outbox.objects.filter(pk=news.pk).exists())
        self.assertFalse((self.root/"captures"/f"outbox-{news.pk}.eml").exists())

    def test_reopen_cancels_pending_finalist_news(self):
        self.save_response(self.data,final=True)
        services.transition_status(self.entry,"shortlisted")
        services.transition_status(self.entry,"finalist")
        services.renew_private_link(self.entry,reopen=True)
        self.assertFalse(Outbox.objects.filter(kind="finalist_news",state__in=["queued","failed"]).exists())


class TransactionalEvidenceLimitTests(ReviewFixture):
    def test_two_five_file_forms_and_service_bypass_cannot_extend_legacy_batch(self):
        from awards.forms import ResponseForm
        from django.utils.datastructures import MultiValueDict
        # The old combined files+links limit is retired. Internal storage has no
        # count policy; public forms AND direct service callers must reject files.
        self.legacy_files([self.pdf(f"legacy-{i}.pdf") for i in range(5)])
        names=set(Evidence.objects.values_list("file",flat=True))
        for batch in range(2):
            uploads=[self.pdf(f"{batch}-{i}.pdf") for i in range(5)]
            form=ResponseForm({},MultiValueDict({"evidence_files":uploads}),entry=self.entry)
            self.assertFalse(form.is_valid())
            self.assertIn("No file uploads", str(form.non_field_errors()))
            with self.assertRaisesMessage(ValidationError,"No file uploads"):
                self.save_response({**self.data,"evidence_files":uploads})
        self.assertEqual(set(Evidence.objects.values_list("file",flat=True)),names)
        self.assertEqual(len([p for p in (self.root/"private").rglob("*") if p.is_file()]),5)
        self.assertFalse(hasattr(self.entry,"response"))

    def test_http_stale_link_count_is_revalidated_under_transaction_not_500(self):
        from awards.forms import ResponseForm
        self.legacy_files([self.pdf(f"legacy-{i}.pdf") for i in range(5)])
        names=set(Evidence.objects.values_list("file",flat=True))
        original=ResponseForm.is_valid
        calls=[]
        def interleave(form):
            valid=original(form)
            calls.append(valid)
            if len(calls)==1:
                self.assertTrue(valid)
                # Mutate prevalidated data; the service must recheck the count
                # under its write fence rather than trust HTTP cleaned_data.
                form.cleaned_data["evidence_links"].extend(
                    f"https://example.test/extra-{i}" for i in range(5))
            return valid
        with patch.object(ResponseForm,"is_valid",interleave):
            result=self.client.post(self.url,{"action":"draft","evidence_links":"https://example.test/extra"})
        self.assertEqual(result.status_code,200)
        self.assertContains(result,"five evidence links")
        self.assertEqual(set(Evidence.objects.values_list("file",flat=True)),names)
        self.assertFalse(hasattr(self.entry,"response"))


class EncodedImageLimitTests(ReviewFixture):
    def test_image_that_expands_past_stored_byte_limit_is_rejected(self):
        import io, random
        from PIL import Image
        from awards.uploads import validate_private_file
        raw=io.BytesIO()
        Image.frombytes("RGB",(64,64),random.Random(72).randbytes(64*64*3)).save(raw,"JPEG",quality=10)
        source=raw.getvalue()
        for photo in (False,True):
            with self.subTest(photo=photo), override_settings(MAX_PRIVATE_FILE_BYTES=len(source)+1):
                upload=SimpleUploadedFile("expands.jpg",source,content_type="image/jpeg")
                with self.assertRaisesMessage(ValidationError,"too large"):
                    validate_private_file(upload,photo=photo)


class MissingResponseQuoteTests(ReviewFixture):
    def result(self):
        from awards.models import Result
        return Result(nomination=self.entry,edition=self.edition,category=self.category,
            kind="finalist",name="Approved synthetic name",quote="Cleared quote",approved=False)

    def test_missing_response_quote_is_field_validation_error(self):
        with self.assertRaises(ValidationError) as caught:
            self.result().clean()
        self.assertIn("quote",caught.exception.message_dict)

    def test_deleted_response_cache_cannot_validate_missing_response_quote(self):
        from awards.models import NomineeResponse
        response=NomineeResponse.objects.create(nomination=self.entry,beneficiary_quote="Cleared quote",quote_permission=True)
        self.entry=Nomination.objects.select_related("response").get(pk=self.entry.pk)
        NomineeResponse.objects.filter(pk=response.pk).delete()
        with self.assertRaises(ValidationError) as caught:
            self.result().clean()
        self.assertIn("quote",caught.exception.message_dict)


@override_settings(TEMPLATES=TEMPLATE_SETTINGS,DEBUG=True,EMAIL_TRANSPORT="capture")
class ConcurrentEvidenceTests(TransactionTestCase):
    def setUp(self):
        ReviewFixture.setUp(self)

    def test_cleanup_callback_failure_does_not_remove_committed_new_upload(self):
        ReviewFixture.store_legacy(self.entry, [ReviewFixture.pdf(self,"old.pdf")])
        old=Evidence.objects.get()
        storage=Evidence._meta.get_field("file").storage
        error=None
        with self.assertLogs("django.db.backends.base",level="ERROR"), patch.object(storage,"delete",side_effect=OSError("synthetic transient storage failure")):
            try:
                ReviewFixture.store_legacy(self.entry, [ReviewFixture.pdf(self,"new.pdf")], remove=[old.pk])
            except OSError as exc:
                error=exc
        self.assertIsNone(error)
        current=Evidence.objects.get()
        self.assertNotEqual(current.file.name,old.file.name)
        self.assertTrue(Path(current.file.path).exists())
        from awards.uploads import reconcile_private_uploads
        reconcile_private_uploads(0)
        self.assertFalse(Path(old.file.path).exists())
        self.assertTrue(Path(current.file.path).exists())

    def test_competing_legacy_replacements_preserve_five_files_without_orphans(self):
        from concurrent.futures import ThreadPoolExecutor
        import threading
        from django.db import connections, OperationalError, connection
        ReviewFixture.store_legacy(self.entry, [ReviewFixture.pdf(self,f"seed-{i}.pdf") for i in range(5)])
        barrier=threading.Barrier(2)
        entry_pk=self.entry.pk
        def submit(batch):
            try:
                entry=Nomination.objects.get(pk=entry_pk)
                data={**self.data,"evidence_files":[ReviewFixture.pdf(self,f"{batch}-{i}.pdf") for i in range(5)]}
                barrier.wait(timeout=10)
                ReviewFixture.store_legacy(entry, data["evidence_files"],
                    remove=Evidence.objects.filter(nomination=entry).values_list("pk",flat=True))
                return "saved"
            except ValidationError:
                return "count rejected"
            except OperationalError:
                if connection.vendor!="sqlite":
                    raise
                return "sqlite lock rejected"
            finally:
                connections["default"].close()
        with ThreadPoolExecutor(max_workers=2) as executor:
            results=list(executor.map(submit,range(2)))
        self.assertGreaterEqual(results.count("saved"),1,results)
        self.assertEqual(Evidence.objects.count(),5)
        self.assertEqual(len(list((self.root/"private"/"entries").rglob("*.pdf"))),5)
        self.assertEqual(
            {Path(item.file.path) for item in Evidence.objects.all()},
            set((self.root/"private"/"entries").rglob("*.pdf")))
        self.assertNotIn("count rejected", results)
        print("Concurrent legacy replacement outcomes:",sorted(results))

    def test_competing_current_intake_uploads_cannot_change_legacy_files(self):
        from concurrent.futures import ThreadPoolExecutor
        import threading
        from django.db import connections, OperationalError, connection
        ReviewFixture.store_legacy(self.entry, [ReviewFixture.pdf(self,f"legacy-{i}.pdf") for i in range(5)])
        names=set(Evidence.objects.values_list("file",flat=True))
        barrier=threading.Barrier(2)
        def submit(batch):
            try:
                entry=Nomination.objects.get(pk=self.entry.pk)
                barrier.wait(timeout=10)
                with self.assertRaisesMessage(ValidationError,"No file uploads"):
                    services.save_response(entry,{**self.data,
                        "evidence_files":[ReviewFixture.pdf(self,f"{batch}-{i}.pdf") for i in range(5)]},token=self.token)
                return "upload rejected"
            except OperationalError:
                if connection.vendor!="sqlite":
                    raise
                return "sqlite lock rejected"
            finally:
                connections["default"].close()
        with ThreadPoolExecutor(max_workers=2) as executor:
            results=list(executor.map(submit,range(2)))
        self.assertGreaterEqual(results.count("upload rejected"),1,results)
        self.assertEqual(set(Evidence.objects.values_list("file",flat=True)),names)
        self.assertEqual({Path(item.file.path) for item in Evidence.objects.all()},
            set((self.root/"private"/"entries").rglob("*.pdf")))
        from awards.models import NomineeResponse
        self.assertFalse(NomineeResponse.objects.exists())
