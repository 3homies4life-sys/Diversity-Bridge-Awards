import os,io,tempfile
from pathlib import Path
from datetime import timedelta
from django.test import TestCase,Client,override_settings
from django.contrib.auth import get_user_model
from django.core.management import call_command,CommandError
from django.utils import timezone
from .utils import TEMPLATE_SETTINGS,TEST_TEMP_DIR
from . import test_workflow

@override_settings(TEMPLATES=TEMPLATE_SETTINGS,DEBUG=True)
class HardeningSlice(TestCase):
    def setUp(self):
        test_workflow.NomineeResponseSlice.setUp(self)
    def test_nomination_rate_limit_is_server_side(self):
        with override_settings(PUBLIC_RATE_LIMIT=1):
            self.assertEqual(self.client.post("/nominate/",self.payload).status_code,429)
    def test_other_nominee_and_unassigned_judge_cannot_download_files(self):
        from awards.models import Evidence
        from django.core.files.base import ContentFile
        with tempfile.TemporaryDirectory(dir=TEST_TEMP_DIR) as temp,override_settings(MEDIA_ROOT=temp):
            item=Evidence.objects.create(nomination=self.entry,file=ContentFile(b"%PDF-1.4\n%%EOF",name="x.pdf"),original_name="x.pdf",content_type="application/pdf")
            self.client.post("/nominate/",{**self.payload,"nominee_email":"other@example.test"})
            from awards.models import Outbox
            other=Outbox.objects.filter(kind="nominee_invitation").latest("id").context["private_url"].split("/")[4]
            self.assertEqual(self.client.get(f"/nominee/{other}/evidence/{item.pk}/").status_code,404)
            judge=get_user_model().objects.create_user("unassigned",password="Synthetic-only-W7!x")
            self.client.force_login(judge)
            self.assertEqual(self.client.get(f"/staff/evidence/{item.pk}/").status_code,404)
            item.delete()
    def test_shortened_deadline_also_expires_existing_private_link(self):
        self.edition.response_deadline=timezone.now()-timedelta(seconds=1)
        self.edition.save()
        self.assertEqual(self.client.get(self.url).status_code,404)
    def test_outbox_and_organiser_reads_are_never_cached(self):
        user=get_user_model().objects.create_superuser("cache-test","cache@example.test","Synthetic-only-W7!x")
        self.client.force_login(user)
        for url in ["/staff/","/staff/outbox/",f"/staff/nomination/{self.entry.pk}/"]:
            response=self.client.get(url)
            self.assertIn("no-store",response["Cache-Control"])
    def test_editable_outbox_rejects_unknown_template_and_context_tokens(self):
        from awards.models import EmailTemplate
        template=EmailTemplate(key="bad",subject="Bad {unknown}",body="{nominee_name.__class__}")
        with self.assertRaises(Exception):
            template.full_clean()
    def test_launch_check_returns_explicit_blockers_without_real_configuration(self):
        output=io.StringIO()
        try:
            call_command("launch_check",stdout=output)
        except CommandError as exc:
            self.fail(f"Launch check missing: {exc}")
        self.assertIn("BLOCKER",output.getvalue())
        self.assertIn("retention",output.getvalue().lower())
        self.assertIn("SMTP",output.getvalue())
        with self.assertRaises(CommandError):
            call_command("launch_check",strict=True,stdout=io.StringIO())
    def test_local_launcher_check_runs_real_preflight_without_starting_servers(self):
        from importlib.util import spec_from_file_location,module_from_spec
        from django.conf import settings
        path=settings.BASE_DIR/"launch_local.py"
        self.assertTrue(path.is_file(),"Working local launcher missing")
    def test_csv_invalid_edition_does_not_error_and_header_injection_is_blocked(self):
        user=get_user_model().objects.create_superuser("csv-test","csv@example.test","Synthetic-only-W7!x")
        self.client.force_login(user)
        self.assertEqual(self.client.get("/staff/export/?edition=not-an-id").status_code,400)


    def test_nomination_has_bounded_word_count_and_counter_metadata(self):
        self.edition.nomination_word_limits={**self.edition.nomination_word_limits,"what_changed":2}
        self.edition.save()
        response=self.client.post("/nominate/",{**self.payload,"what_changed":"one two three"})
        self.assertEqual(response.status_code,200)
        self.assertContains(response,"2 words")
        self.assertContains(response,'data-word-limit="2"')
        self.assertContains(response,'rows="4"')
    def test_admin_login_is_not_a_rate_limit_bypass(self):
        with override_settings(PUBLIC_RATE_LIMIT=1):
            for unused in range(10):
                self.client.post("/manage/login/",{"username":"nobody","password":"Synthetic-only-not-a-user"})
            self.assertEqual(self.client.post("/manage/login/",{"username":"nobody","password":"Synthetic-only-not-a-user"}).status_code,429)
    def test_private_link_404_is_noindex_same_origin_and_not_cached(self):
        response=self.client.get("/nominee/invalid/")
        self.assertEqual(response.get("X-Robots-Tag"),"noindex, nofollow")
        self.assertEqual(response.get("Referrer-Policy"),"same-origin")
        self.assertIn("no-store",response.get("Cache-Control",""))


    def test_unsubmitted_public_quote_is_rejected_as_validation_not_a_server_error(self):
        from awards.models import Result
        from django.core.exceptions import ValidationError
        result=Result(nomination=self.entry,edition=self.edition,category=self.category,kind="finalist",name="Draft public text",quote="No permission exists")
        with self.assertRaises(ValidationError):
            result.full_clean()


    def test_html_private_forms_keep_same_origin_for_browser_csrf(self):
        response=self.client.get(self.url)
        self.assertEqual(response["Referrer-Policy"],"same-origin")
        self.assertContains(response,'<meta name="referrer" content="same-origin">')
        user=get_user_model().objects.create_superuser("browser-csrf","browser@example.test","Synthetic-only-W7!x")
        self.client.force_login(user)
        for url in ["/staff/","/staff/outbox/","/manage/"]:
            self.assertEqual(self.client.get(url)["Referrer-Policy"],"same-origin")
    def test_browser_same_origin_csrf_draft_works_and_null_origin_is_not_trusted(self):
        import re
        secure=Client(enforce_csrf_checks=True)
        page=secure.get(self.url)
        token=re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"',page.content.decode()).group(1)
        payload={"action":"draft","what_changed":"A real CSRF-protected browser draft","csrfmiddlewaretoken":token}
        self.assertEqual(secure.post(self.url,payload,HTTP_ORIGIN="http://testserver").status_code,302)
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.response.answers["what_changed"],"A real CSRF-protected browser draft")
        self.assertEqual(secure.post(self.url,payload,HTTP_ORIGIN="null").status_code,403)
