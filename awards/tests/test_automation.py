import os,tempfile,socketserver,threading
from datetime import date, datetime, timedelta
from unittest.mock import patch
from pathlib import Path
from django.test import TestCase,override_settings
from django.utils import timezone
from django.core.management import call_command
from django.core.exceptions import ValidationError
from .utils import TEMPLATE_SETTINGS,TEST_TEMP_DIR
from . import test_workflow

class SMTPHandler(socketserver.StreamRequestHandler):
    def handle(self):
        self.wfile.write(b"220 localhost synthetic test SMTP\r\n")
        while True:
            line=self.rfile.readline()
            if not line:
                return
            cmd=line.upper()
            if cmd.startswith(b"DATA"):
                self.wfile.write(b"354 End with dot\r\n")
                data=[]
                while True:
                    piece=self.rfile.readline()
                    if piece in {b".\r\n",b""}:
                        break
                    data.append(piece)
                self.server.messages.append(b"".join(data))
                self.wfile.write(b"250 accepted\r\n")
            elif cmd.startswith(b"QUIT"):
                self.wfile.write(b"221 bye\r\n")
                return
            else:
                self.wfile.write(b"250 localhost\r\n")

@override_settings(TEMPLATES=TEMPLATE_SETTINGS,DEBUG=True)
class AutomationSlice(TestCase):
    def setUp(self):
        test_workflow.NomineeResponseSlice.setUp(self)
        self.temp=tempfile.TemporaryDirectory(dir=TEST_TEMP_DIR)
        self.addCleanup(self.temp.cleanup)
        self.env=override_settings(VAR_DIR=Path(self.temp.name),EMAIL_TRANSPORT="capture")
        self.env.enable()
        self.addCleanup(self.env.disable)
    def test_capture_is_real_private_file_not_delivery_and_retry_is_deduped(self):
        from awards import services
        self.assertTrue(hasattr(services,"process_outbox"),"Real outbox worker is missing")
        from awards.models import Outbox,EmailTemplate
        template=EmailTemplate.objects.get(key="nominator_receipt")
        template.subject="Edited receipt {reference}"
        template.save()
        self.assertEqual(services.process_outbox(),3)
        job=Outbox.objects.get(kind="nominator_receipt")
        self.assertEqual(job.state,"captured")
        captured=Path(self.temp.name)/"captures"/job.capture_path
        self.assertTrue(captured.exists())
        self.assertIn("Edited receipt",captured.read_text())
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.status,"nominated")
        self.assertEqual(services.process_outbox(),0)
    def test_real_loopback_smtp_marks_invitation_sent_not_just_captured(self):
        from awards import services
        self.assertTrue(hasattr(services,"process_outbox"),"SMTP transport is missing")
        server=socketserver.ThreadingTCPServer(("127.0.0.1",0),SMTPHandler)
        server.messages=[]
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            with override_settings(EMAIL_TRANSPORT="smtp",EMAIL_HOST="127.0.0.1",EMAIL_PORT=server.server_address[1],EMAIL_USE_TLS=False,EMAIL_USE_SSL=False,EMAIL_HOST_USER="",EMAIL_HOST_PASSWORD=""):
                services.process_outbox()
            self.assertEqual(len(server.messages),3)
            self.entry.refresh_from_db()
            self.assertEqual(self.entry.status,"emailed")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)
    def test_configured_reminders_are_due_unfinished_and_deduped(self):
        from awards import services
        self.assertTrue(hasattr(services,"schedule_reminders"),"Reminder scheduler missing")
        from awards.models import Outbox
        self.assertEqual(services.schedule_reminders(),0)
        self.edition.response_deadline=timezone.now()+timedelta(days=2)
        self.edition.reminder_offsets=[3]
        self.edition.reminders_confirmed=False
        self.edition.save()
        self.assertEqual(services.schedule_reminders(),0)
        self.assertFalse(Outbox.objects.filter(kind="reminder").exists())
        self.edition.reminders_confirmed=True
        self.edition.save()
        self.assertEqual(services.schedule_reminders(),1)
        self.assertEqual(services.schedule_reminders(),0)
        self.assertEqual(Outbox.objects.filter(kind="reminder").count(),1)
        self.client.post(self.url,self.complete)
        self.assertEqual(services.schedule_reminders(),0)
    def test_status_transition_requires_complete_and_finalist_news_is_once(self):
        from awards import services
        self.assertTrue(hasattr(services,"transition_status"),"Controlled status service missing")
        with self.assertRaises(ValidationError):
            services.transition_status(self.entry,"finalist")
        self.client.post(self.url,self.complete)
        self.entry.refresh_from_db()
        services.transition_status(self.entry,"shortlisted")
        services.transition_status(self.entry,"finalist")
        services.transition_status(self.entry,"finalist")
        from awards.models import Outbox
        self.assertEqual(Outbox.objects.filter(kind="finalist_news").count(),1)
    def test_failures_backoff_and_can_be_retried_without_duplicate_job(self):
        from awards import services
        self.assertTrue(hasattr(services,"process_outbox"),"Retry worker missing")
        from awards.models import Outbox
        with override_settings(EMAIL_TRANSPORT="invalid"):
            services.process_outbox()
        job=Outbox.objects.get(kind="nominee_invitation")
        self.assertEqual(job.state,"failed")
        self.assertEqual(job.attempts,1)
        self.assertGreater(job.next_attempt_at,timezone.now())
        self.assertEqual(services.process_outbox(),0)
        Outbox.objects.filter(pk=job.pk).update(next_attempt_at=timezone.now())
        self.assertEqual(services.process_outbox(),1)
        self.assertEqual(Outbox.objects.count(),3)
    def test_anonymisation_revokes_removes_files_and_related_messages(self):
        from awards import services
        self.assertTrue(hasattr(services,"anonymise_nomination"),"Anonymisation workflow missing")
        services.process_outbox()
        from awards.models import Outbox,NomineeResponse
        self.client.post(self.url,{"action":"draft","what_changed":"Private answer"})
        with self.captureOnCommitCallbacks(execute=True):
            services.anonymise_nomination(self.entry)
        self.entry.refresh_from_db()
        self.assertIsNone(self.entry.token_digest)
        self.assertEqual(self.entry.nominee_email,"")
        self.assertEqual(Outbox.objects.count(),0)
        self.assertFalse(NomineeResponse.objects.exists())
        self.assertEqual(list((Path(self.temp.name)/"captures").glob("*.eml")),[])
        self.assertEqual(self.client.get(self.url).status_code,404)
    def test_retention_does_nothing_without_confirmed_policy(self):
        from awards import services
        self.assertTrue(hasattr(services,"apply_retention"),"Retention safeguard missing")
        from awards.models import Nomination
        Nomination.objects.filter(pk=self.entry.pk).update(created_at=timezone.now()-timedelta(days=10))
        # Creation age cannot activate erasure: the approved anchor is Awards Night.
        self.edition.awards_night_date=date(2024,8,31)
        self.edition.retention_policy_confirmed=False
        self.edition.save()
        with patch("awards.services.timezone.now",return_value=timezone.make_aware(datetime(2025,2,28,12))):
            self.assertEqual(services.apply_retention(),0)
            self.entry.refresh_from_db()
            self.assertIsNone(self.entry.anonymised_at)
            self.assertEqual(self.entry.nominee_email,"nominee@example.test")
            self.edition.retention_policy_confirmed=True
            self.edition.save()
        # Six calendar months clamps August 31 to February 28, not a day count.
        with patch("awards.services.timezone.now",return_value=timezone.make_aware(datetime(2025,2,27,12))):
            self.assertEqual(services.apply_retention(),0)
        with patch("awards.services.timezone.now",return_value=timezone.make_aware(datetime(2025,2,28,12))):
            self.assertEqual(services.apply_retention(),1)
        self.entry.refresh_from_db()
        self.assertIsNotNone(self.entry.anonymised_at)
        self.assertEqual(self.entry.nominee_email,"")
        self.assertEqual(self.client.get(self.url).status_code,404)
