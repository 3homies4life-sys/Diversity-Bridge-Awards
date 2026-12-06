"""SEC-02: HTTP/service writes fenced against committed eligibility changes."""
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.http import Http404
from django.shortcuts import get_object_or_404 as real_get_object_or_404
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from awards.models import Category, ConflictFlag, Edition, JudgeAssignment, Nomination, NomineeResponse
from awards.services import anonymise_nomination, renew_private_link, save_judge_conflict
from .utils import TEMPLATE_SETTINGS, TEST_TEMP_DIR


@override_settings(TEMPLATES=TEMPLATE_SETTINGS, DEBUG=True)
class JudgeConflictFencingTests(TransactionTestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="judge-conflict-", dir=TEST_TEMP_DIR)
        self.addCleanup(temporary.cleanup)
        runtime = Path(temporary.name)
        storage = override_settings(VAR_DIR=runtime, MEDIA_ROOT=runtime / "private")
        storage.enable()
        self.addCleanup(storage.disable)
        self.edition = Edition.objects.create(slug="conflict", label="Synthetic review")
        self.category = Category.objects.create(edition=self.edition, slug="review", name="Review")
        self.judge = get_user_model().objects.create_user("conflict-judge")
        self.assignment = JudgeAssignment.objects.create(judge=self.judge, category=self.category)
        self.entry = Nomination.objects.create(
            edition=self.edition, category=self.category, nominee_name="Synthetic nominee",
            nominee_email="nominee@example.test", nominator_name="Synthetic nominator",
            nominator_email="nominator@example.test", fingerprint="security02-fixture",
            token_expires_at=timezone.now(), status="complete")
        self.response = NomineeResponse.objects.create(nomination=self.entry,
            completed_at=timezone.now(), answers={"what_changed": "Read only answer"})
        self.client.force_login(self.judge)
        self.url = reverse("judge_detail", args=[self.entry.pk])
        self.note = "SEC02 synthetic stale private note"

    def audit_snapshot(self):
        return list(LogEntry.objects.order_by("pk").values())

    def add_audit(self, instance):
        LogEntry.objects.create(user=self.judge,
            content_type=ContentType.objects.get_for_model(type(instance)),
            object_id=str(instance.pk), object_repr="Synthetic pre-existing record",
            action_flag=CHANGE, change_message="Synthetic audit before eligibility change")

    def stale_post(self, change, *, existing=False):
        if existing:
            # Retain IDs before the first flag removes HTTP visibility; a
            # blocked GET must never supply the stale service input.
            nomination_id, judge_id = self.entry.pk, self.judge.pk
            self.assertContains(self.client.get(self.url), "Read only answer")
            flag, created = save_judge_conflict(nomination_id, judge_id, "Original note")
            self.assertTrue(created)
            self.add_audit(flag)
            self.add_audit(self.entry)
            for unused in range(2):
                self.assertEqual(self.client.get(self.url).status_code, 404)
                self.assertEqual(self.client.post(self.url, {"action": "conflict", "note": self.note}).status_code, 404)
            self.assertTrue(connection.get_autocommit())
            change()
            self.assertTrue(connection.get_autocommit())
            after_flags = list(ConflictFlag.objects.order_by("pk").values())
            after_audit = self.audit_snapshot()
            # Real guarded mutation after the competing commit must not
            # overwrite an old flag or recreate erased personal data/audit.
            with self.assertRaises(Http404):
                save_judge_conflict(nomination_id, judge_id, self.note)
            self.assertEqual(list(ConflictFlag.objects.order_by("pk").values()), after_flags)
            self.assertEqual(self.audit_snapshot(), after_audit)
            self.assertFalse(ConflictFlag.objects.filter(note=self.note).exists())
            self.assertFalse(LogEntry.objects.filter(change_message__contains=self.note).exists())
            self.assertEqual(self.client.get(self.url).status_code, 404)
            return
        self.add_audit(self.entry)
        after_change = {}

        def interleave(*args, **kwargs):
            cached = real_get_object_or_404(*args, **kwargs)
            # Prove that authorisation really was eligible and materialised before
            # the competing mutation commits. No production query/service is mocked.
            self.assertEqual(cached.pk, self.entry.pk)
            self.assertTrue(cached.is_complete)
            self.assertTrue(connection.get_autocommit())
            change()
            self.assertTrue(connection.get_autocommit())
            after_change["flags"] = list(ConflictFlag.objects.order_by("pk").values())
            after_change["audit"] = self.audit_snapshot()
            return cached

        with patch("awards.views.get_object_or_404", side_effect=interleave) as lookup:
            result = self.client.post(self.url, {"action": "conflict", "note": self.note})
        self.assertEqual(lookup.call_count, 1)
        # Read back before asserting the HTTP status so RED proves the persisted
        # privacy defect rather than just a response-code difference.
        self.assertEqual(list(ConflictFlag.objects.order_by("pk").values()), after_change["flags"])
        self.assertEqual(self.audit_snapshot(), after_change["audit"])
        self.assertFalse(ConflictFlag.objects.filter(note=self.note).exists())
        self.assertFalse(LogEntry.objects.filter(change_message__contains=self.note).exists())
        self.assertEqual(result.status_code, 404)
        self.assertNotIn(self.note.encode(), result.content)
        self.assertIn("no-store", result["Cache-Control"])
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_anonymisation_cannot_recreate_conflict_or_private_audit(self):
        self.stale_post(lambda: anonymise_nomination(self.entry))
        self.entry.refresh_from_db()
        self.assertIsNotNone(self.entry.anonymised_at)
        self.assertFalse(NomineeResponse.objects.filter(nomination=self.entry).exists())
        self.assertFalse(LogEntry.objects.exists())

    def test_anonymisation_cannot_restore_existing_conflict(self):
        self.stale_post(lambda: anonymise_nomination(self.entry), existing=True)
        self.assertFalse(ConflictFlag.objects.exists())
        self.assertFalse(LogEntry.objects.exists())

    def test_reopen_cannot_create_conflict_from_cached_completion(self):
        self.stale_post(lambda: renew_private_link(self.entry, reopen=True))
        self.response.refresh_from_db()
        self.entry.refresh_from_db()
        self.assertIsNone(self.response.completed_at)
        self.assertEqual(self.entry.status, "nominated")

    def test_reopen_cannot_overwrite_existing_conflict(self):
        self.stale_post(lambda: renew_private_link(self.entry, reopen=True), existing=True)

    def test_incomplete_response_cannot_create_conflict_despite_complete_status(self):
        self.stale_post(lambda: NomineeResponse.objects.filter(pk=self.response.pk).update(completed_at=None))

    def test_incomplete_response_cannot_overwrite_existing_conflict(self):
        self.stale_post(lambda: NomineeResponse.objects.filter(pk=self.response.pk).update(completed_at=None), existing=True)

    def test_assignment_revocation_cannot_create_conflict_from_cached_scope(self):
        self.stale_post(lambda: JudgeAssignment.objects.filter(pk=self.assignment.pk).delete())

    def test_assignment_revocation_cannot_overwrite_existing_conflict(self):
        self.stale_post(lambda: JudgeAssignment.objects.filter(pk=self.assignment.pk).delete(), existing=True)

    def test_completed_status_removal_cannot_create_conflict(self):
        self.stale_post(lambda: Nomination.objects.filter(pk=self.entry.pk).update(status="declined"))

    def test_competing_filebacked_writers_cannot_bypass_parent_fence(self):
        """Hold the real HTTP write just before SQL persistence, not a timing sleep."""
        import queue
        import threading
        from django.db import OperationalError, connections
        from django.test import Client

        database = str(connection.settings_dict["NAME"])
        if connection.vendor != "sqlite" or database == ":memory:" or "mode=memory" in database:
            self.skipTest("Run this module with a real file-backed SQLite test database")
        for change in ("reopen", "revoke", "anonymise"):
            with self.subTest(change=change):
                # Restore only this synthetic fixture's completion/assignment
                # between cases; erasure runs last and is never undone.
                Nomination.objects.filter(pk=self.entry.pk).update(status="complete")
                # Each synthetic race starts before the first conflict flag;
                # retaining the prior flag correctly blocks the HTTP write.
                ConflictFlag.objects.filter(nomination=self.entry, judge=self.judge).delete()
                NomineeResponse.objects.update_or_create(nomination=self.entry,
                    defaults={"completed_at": timezone.now()})
                JudgeAssignment.objects.get_or_create(judge=self.judge, category=self.category)
                ready = threading.Event()
                release = threading.Event()
                attempted = threading.Event()
                finished = threading.Event()
                outcomes = queue.Queue()
                client = Client()
                client.force_login(self.judge)

                def post():
                    db = connections["default"]
                    paused = False

                    def before_flag_sql(execute, sql, params, many, context):
                        nonlocal paused
                        if not paused and sql.lstrip().upper().startswith(("INSERT", "UPDATE")) and '"awards_conflictflag"' in sql:
                            paused = True
                            ready.set()
                            if not release.wait(10):
                                raise AssertionError("Conflict transaction was not released")
                        return execute(sql, params, many, context)

                    try:
                        with db.execute_wrapper(before_flag_sql):
                            result = client.post(self.url, {"action": "conflict", "note": "Concurrent note"})
                        outcomes.put(("http", result.status_code))
                    except BaseException as exc:
                        outcomes.put(("http_error", type(exc).__name__))
                    finally:
                        db.close()

                def mutate():
                    db = connections["default"]

                    def observe_write(execute, sql, params, many, context):
                        if sql.lstrip().upper().startswith(("UPDATE", "DELETE")):
                            attempted.set()
                        return execute(sql, params, many, context)

                    try:
                        db.ensure_connection()
                        with db.cursor() as cursor:
                            cursor.execute("PRAGMA busy_timeout=100")
                        with db.execute_wrapper(observe_write):
                            if change == "anonymise":
                                anonymise_nomination(self.entry)
                            elif change == "reopen":
                                renew_private_link(self.entry, reopen=True)
                            else:
                                JudgeAssignment.objects.filter(pk=self.assignment.pk).delete()
                        outcomes.put(("mutation", "committed"))
                    except OperationalError as exc:
                        if "locked" not in str(exc).lower():
                            outcomes.put(("mutation_error", type(exc).__name__))
                        else:
                            outcomes.put(("mutation", "sqlite lock rejected"))
                    except BaseException as exc:
                        outcomes.put(("mutation_error", type(exc).__name__))
                    finally:
                        db.close()
                        finished.set()

                writer = threading.Thread(target=post)
                contender = threading.Thread(target=mutate)
                writer.start()
                try:
                    self.assertTrue(ready.wait(10), "HTTP request never reached the conflict write")
                    contender.start()
                    self.assertTrue(attempted.wait(10), "Competing connection never attempted a real write")
                    self.assertTrue(finished.wait(10), "SQLite contender did not fail closed within its lock timeout")
                    preliminary = list(outcomes.queue)
                    self.assertEqual(preliminary, [("mutation", "sqlite lock rejected")])
                finally:
                    release.set()
                    writer.join(10)
                    if contender.ident:
                        contender.join(10)
                self.assertFalse(writer.is_alive())
                self.assertFalse(contender.is_alive())
                recorded = sorted(outcomes.queue)
                self.assertEqual(recorded, [("http", 302), ("mutation", "sqlite lock rejected")])
                self.assertEqual(ConflictFlag.objects.get(nomination=self.entry).note, "Concurrent note")
                self.assertFalse(LogEntry.objects.exists())
                # An actual subsequent commit must still win over the saved
                # conflict. Erasure removes it; revoked/incomplete reads deny it.
                if change == "anonymise":
                    anonymise_nomination(self.entry)
                    self.assertFalse(ConflictFlag.objects.filter(nomination=self.entry).exists())
                elif change == "reopen":
                    renew_private_link(self.entry, reopen=True)
                    self.assertEqual(self.client.post(self.url, {"action": "conflict", "note": self.note}).status_code, 404)
                else:
                    JudgeAssignment.objects.filter(pk=self.assignment.pk).delete()
                    self.assertEqual(self.client.post(self.url, {"action": "conflict", "note": self.note}).status_code, 404)
                self.assertFalse(ConflictFlag.objects.filter(note=self.note).exists())
                self.assertFalse(LogEntry.objects.exists())

    def test_normal_create_update_and_read_only_answers_preserve_status_permissions(self):
        before_entry = Nomination.objects.values().get(pk=self.entry.pk)
        before_response = NomineeResponse.objects.values().get(pk=self.response.pk)
        self.assertContains(self.client.get(self.url), "Read only answer")
        self.assertEqual(self.client.post(self.url, {"action": "status", "status": "winner"}).status_code, 400)
        self.assertEqual(self.client.post(self.url, {"action": "conflict", "note": "x" * 1001}).status_code, 400)
        self.assertFalse(ConflictFlag.objects.exists())
        self.assertEqual(self.client.post(self.url, {"action": "conflict", "note": "First note"}).status_code, 302)
        flag = ConflictFlag.objects.get()
        self.assertEqual(flag.note, "First note")
        self.assertEqual(self.client.post(self.url, {"action": "conflict", "note": "Updated note",
            "status": "winner", "what_changed": "Forbidden answer"}).status_code, 404)
        for unused in range(2):
            denied = self.client.get(self.url)
            self.assertEqual(denied.status_code, 404)
            self.assertNotIn(b"Read only answer", denied.content)
            self.assertIn("no-store", denied["Cache-Control"])
        self.assertNotContains(self.client.get("/judge/"), "Synthetic nominee")
        flag.refresh_from_db()
        self.assertEqual(flag.note, "First note")
        self.assertEqual(ConflictFlag.objects.count(), 1)
        # updated_at may be touched by the existing SQLite no-op write fence,
        # but all actual nomination and response values must stay unchanged.
        self.assertEqual(Nomination.objects.values().get(pk=self.entry.pk), before_entry)
        self.assertEqual(NomineeResponse.objects.values().get(pk=self.response.pk), before_response)
        self.assertFalse(LogEntry.objects.exists())
        self.assertEqual(self.client.post(self.url, {"action": "status", "status": "winner"}).status_code, 404)
        self.assertEqual(self.client.post(self.url, {"action": "conflict", "note": "x" * 1001}).status_code, 404)
        flag.refresh_from_db()
        self.assertEqual(flag.note, "First note")
        self.client.logout()
        self.assertEqual(self.client.post(self.url, {"action": "conflict"}).status_code, 302)
        self.client.force_login(get_user_model().objects.create_user("unassigned-judge"))
        self.assertEqual(self.client.post(self.url, {"action": "conflict"}).status_code, 404)
        self.assertEqual(ConflictFlag.objects.count(), 1)
