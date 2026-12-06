import io
from datetime import timedelta
from django.test import TestCase,Client,override_settings
from django.core.management import call_command
from django.contrib.auth import get_user_model
from django.utils import timezone
from django.core.exceptions import ValidationError
from .utils import TEMPLATE_SETTINGS,TEST_TEMP_DIR
from . import test_workflow

@override_settings(TEMPLATES=TEMPLATE_SETTINGS,DEBUG=True)
class OrganiserSlice(TestCase):
    def setUp(self):
        test_workflow.NomineeResponseSlice.setUp(self)
        self.organiser=get_user_model().objects.create_superuser("synthetic-organiser","organiser@example.test","Synthetic-only-7!fX-safe")
        self.client.force_login(self.organiser)
    def test_dashboard_filters_export_and_controlled_transitions(self):
        self.assertEqual(self.client.get("/staff/").status_code,200)
        self.assertContains(self.client.get("/staff/"),"Synthetic nominee")
        self.assertNotContains(self.client.get("/staff/?status=winner"),"Synthetic nominee")
        detail=f"/staff/nomination/{self.entry.pk}/"
        self.assertEqual(self.client.post(detail,{"action":"status","status":"winner"}).status_code,302)
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.status,"nominated")
        self.client.logout()
        self.client.post(self.url,self.complete)
        self.client.force_login(self.organiser)
        self.client.post(detail,{"action":"status","status":"shortlisted"})
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.status,"shortlisted")
        self.entry.nominee_name="=FORMULA()"
        self.entry.save()
        exported=self.client.get("/staff/export/")
        self.assertContains(exported,"'=FORMULA()")
        self.assertNotIn(self.entry.token_digest,exported.content.decode())
    def test_deletion_requires_confirmation_and_reopen_revokes_old_link(self):
        self.assertEqual(self.client.get("/staff/").status_code,200)
        self.client.logout()
        self.client.post(self.url,self.complete)
        self.client.force_login(self.organiser)
        detail=f"/staff/nomination/{self.entry.pk}/"
        self.client.post(detail,{"action":"reopen"})
        self.entry.refresh_from_db()
        self.assertFalse(self.entry.is_complete)
        self.assertEqual(self.client.get(self.url).status_code,404)
        self.client.post(detail,{"action":"anonymise"})
        self.entry.refresh_from_db()
        self.assertIsNone(self.entry.anonymised_at)
        self.client.post(detail,{"action":"anonymise","confirm":"on"})
        self.entry.refresh_from_db()
        self.assertIsNotNone(self.entry.anonymised_at)
    def test_admin_has_cms_and_human_question_editor(self):
        from django.contrib import admin
        from awards import models
        self.assertIn(models.Nomination,admin.site._registry)
        for model in [models.SiteContent,models.Edition,models.Category,models.Event,models.ProgrammeItem,models.Sponsor,models.Supporter,models.MakerCredit,models.Result,models.EmailTemplate,models.FestivalInterest,models.JudgeAssignment,models.ConflictFlag]:
            self.assertIn(model,admin.site._registry)
        response=self.client.get(f"/manage/awards/category/{self.category.pk}/change/")
        self.assertContains(response,'name="question_1"')
    def test_csrf_and_logout_are_enforced(self):
        secure=Client(enforce_csrf_checks=True)
        self.assertEqual(secure.post("/nominate/",self.payload).status_code,403)
        self.assertEqual(self.client.get("/staff/logout/").status_code,405)

@override_settings(TEMPLATES=TEMPLATE_SETTINGS,DEBUG=True)
class ContentSeedSlice(TestCase):
    def test_seed_is_idempotent_exact_ten_no_recipients_or_accounts_and_preserves_cms_edits(self):
        out=io.StringIO()
        try:
            call_command("seed_content",stdout=out)
        except Exception as exc:
            self.fail(f"Seed command must run: {exc}")
        from awards.models import Edition,Category,SiteContent,Event,Result,Sponsor,Supporter,MakerCredit
        self.assertEqual(Category.objects.count(),10)
        self.assertEqual(Category.objects.filter(object_type="keystone").count(),1)
        self.assertEqual(Category.objects.filter(special_requirement="age").count(),1)
        self.assertEqual(Category.objects.filter(special_requirement="partners").count(),1)
        self.assertIsNone(Edition.objects.get().year)
        self.assertFalse(Edition.objects.get().allow_uploads)
        site=SiteContent.objects.get()
        site.hero_title="CMS edit"
        site.save()
        call_command("seed_content",stdout=out)
        site.refresh_from_db()
        self.assertEqual(site.hero_title,"CMS edit")
        self.assertEqual(Category.objects.count(),10)
        self.assertFalse(get_user_model().objects.exists())
        for model in [Result,Sponsor,Supporter,MakerCredit]:
            self.assertEqual(model.objects.count(),0)
        self.assertFalse(any(e.ticket_embed_url for e in Event.objects.all()))
    def test_ticket_configuration_rejects_injection_and_is_honest_when_closed(self):
        from awards.models import Edition,Event
        edition=Edition.objects.create(slug="ticket",label="Tickets")
        event=Event(edition=edition,kind="awards",title="Night")
        self.assertEqual(event.ticket_embed_url,"")
        event.ticket_provider="eventbrite"
        event.provider_event_id='42" onload="alert(1)'
        event.ticket_sales_open=True
        with self.assertRaises(ValidationError):
            event.full_clean()
        self.assertEqual(event.ticket_embed_url,"")
        event.provider_event_id="123456789"
        self.assertIn("eid=123456789",event.ticket_embed_url)
    def test_staged_results_require_completion_consent_and_approval(self):
        test_workflow.NomineeResponseSlice.setUp(self)
        self.assertEqual(self.client.post(self.url,{**self.complete,"publication_consent":"on"}).status_code,302)
        from awards.models import Result
        from awards.services import public_results
        self.entry.refresh_from_db()
        result=Result.objects.create(nomination=self.entry,edition=self.edition,category=self.category,kind="winner",name="Synthetic approved person",approved=True)
        self.assertEqual(public_results(self.edition).count(),0)
        self.edition.results_stage="finalists"
        self.edition.save()
        self.assertEqual(public_results(self.edition).count(),0)
        self.edition.results_stage="winners"
        self.edition.save()
        self.assertEqual(public_results(self.edition).count(),1)
        self.entry.response.publication_consent=False
        self.entry.response.save()
        self.assertEqual(public_results(self.edition).count(),0)


@override_settings(TEMPLATES=TEMPLATE_SETTINGS,DEBUG=True)
class OutboxEditingSlice(TestCase):
    def setUp(self):
        test_workflow.NomineeResponseSlice.setUp(self)
        user=get_user_model().objects.create_superuser("mail-editor","mail-editor@example.test","Synthetic-only-W7!x")
        self.client.force_login(user)
    def test_pending_message_can_be_edited_without_a_new_job_or_json(self):
        from awards.models import Outbox
        job=Outbox.objects.get(kind="nominator_receipt")
        url=f"/staff/outbox/{job.pk}/"
        self.assertContains(self.client.get(url),'name="custom_body"')
        self.assertEqual(self.client.post(url,{"action":"edit","recipient":"corrected@example.test","custom_subject":"Corrected receipt","custom_body":"A corrected plain-text message."}).status_code,302)
        job.refresh_from_db()
        self.assertEqual(job.recipient,"corrected@example.test")
        self.assertEqual(job.custom_body,"A corrected plain-text message.")
        self.assertEqual(Outbox.objects.count(),3)
    def test_organiser_can_withdraw_publication_without_reopening(self):
        self.client.logout()
        self.client.post(self.url,{**self.complete,"publication_consent":"on"})
        self.client.force_login(get_user_model().objects.get(username="mail-editor"))
        self.client.post(f"/staff/nomination/{self.entry.pk}/",{"action":"withdraw_publication"})
        self.entry.refresh_from_db()
        self.assertFalse(self.entry.response.publication_consent)
        self.assertTrue(self.entry.is_complete)
    def test_anonymisation_clears_related_admin_personal_payloads_and_private_files(self):
        import os,tempfile
        from pathlib import Path
        from django.contrib.admin.models import LogEntry,CHANGE
        from django.contrib.contenttypes.models import ContentType
        from awards.models import Evidence
        from awards.services import anonymise_nomination
        from django.core.files.base import ContentFile
        content_type=ContentType.objects.get_for_model(self.entry)
        LogEntry.objects.create(user=self.client.session.get("_auth_user_id") and get_user_model().objects.get(username="mail-editor"),content_type=content_type,object_id=str(self.entry.pk),object_repr="Synthetic private name",action_flag=CHANGE,change_message="Personal correction")
        with tempfile.TemporaryDirectory(dir=TEST_TEMP_DIR) as temp,override_settings(MEDIA_ROOT=temp):
            item=Evidence.objects.create(nomination=self.entry,file=ContentFile(b"%PDF-1.4\n%%EOF",name="proof.pdf"),original_name="proof.pdf",content_type="application/pdf")
            path=Path(item.file.path)
            with self.captureOnCommitCallbacks(execute=True):
                anonymise_nomination(self.entry)
            self.assertFalse(path.exists())
        self.assertFalse(LogEntry.objects.filter(content_type=content_type,object_id=str(self.entry.pk)).exists())


    def test_reopened_completion_gets_a_fresh_receipt_but_refresh_does_not(self):
        from awards.models import Outbox
        from awards.services import renew_private_link
        self.client.logout()
        self.client.post(self.url,self.complete)
        self.entry.refresh_from_db()
        renew_private_link(self.entry,reopen=True)
        url=Outbox.objects.filter(kind="nominee_invitation").latest("id").context["private_url"].split("http://127.0.0.1:8000")[-1]
        self.client.post(url,self.complete)
        self.client.post(url,self.complete)
        self.assertEqual(Outbox.objects.filter(kind="response_receipt").count(),2)
    def test_category_editor_saves_real_questions_without_raw_json(self):
        from awards.admin import CategoryEditor
        editor_fields=CategoryEditor(instance=self.category).fields
        self.assertNotIn('question_word_limits',editor_fields)
        for i in range(1,4):
            self.assertIn(f'question_limit_{i}',editor_fields)
        fields={"edition":self.edition.pk,"slug":self.category.slug,"position":1,"name":"Updated category","audience":"Person","tags":["people"],"summary":"Summary","description":"Description","object_type":"stone","special_requirement":"","question_1":"New one?","question_2":"New two?","question_3":"New three?","question_limit_1":101,"question_limit_2":102,"question_limit_3":103,"_save":"Save"}
        response=self.client.post(f"/manage/awards/category/{self.category.pk}/change/",fields)
        self.assertEqual(response.status_code,302)
        self.category.refresh_from_db()
        self.assertEqual(self.category.judging_questions,["New one?","New two?","New three?"])
        self.assertEqual(self.category.question_word_limits,[101,102,103])
