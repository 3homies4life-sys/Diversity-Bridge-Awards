from django.test import TestCase, override_settings
from .utils import TEMPLATE_SETTINGS
@override_settings(TEMPLATES=TEMPLATE_SETTINGS)
class NominationSlice(TestCase):
    def test_nomination_screen_is_real_form(self):
        response = self.client.get("/nominate/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="nominee_email"')


@override_settings(TEMPLATES=TEMPLATE_SETTINGS, DEBUG=True)
class PersistedNominationSlice(TestCase):
    def setUp(self):
        from awards.models import Edition, Category
        self.edition = Edition.objects.create(slug="test",label="Test")
        self.category = Category.objects.create(edition=self.edition,slug="champion",name="Champion",judging_questions=["One?","Two?","Three?"])
        self.payload = dict(nominee_name="Synthetic nominee",nominee_email="nominee@example.test",nominator_name="Synthetic nominator",nominator_email="nominator@example.test",category=self.category.pk,what_changed="Change",who_benefited="People",how_known="Evidence",will_last="Plans",consent="on")
    def test_save_persists_nomination_queues_private_invite_and_dedupes_refresh(self):
        from django.apps import apps
        response = self.client.post("/nominate/",self.payload)
        self.assertEqual(response.status_code,302)
        Nomination = apps.get_model("awards","Nomination")
        Outbox = apps.get_model("awards","Outbox")
        entry = Nomination.objects.get()
        self.assertEqual(entry.status,"nominated")
        self.assertEqual(len(entry.token_digest),64)
        self.assertEqual(Outbox.objects.count(),3)
        job = Outbox.objects.get(kind="nominee_invitation")
        self.assertIn("/nominee/",job.context["private_url"])
        self.assertNotContains(self.client.get(response.url),job.context["private_url"])
        self.client.post("/nominate/",self.payload)
        self.assertEqual(Nomination.objects.count(),1)
    def test_slug_preselection_is_scoped_and_safe(self):
        response = self.client.get("/nominate/?category=champion")
        self.assertEqual(response.context["form"].initial["category"],self.category)
        self.assertIsNone(self.client.get("/nominate/?category=unknown").context["form"].initial["category"])
    def test_production_rejects_unapproved_window(self):
        with override_settings(DEBUG=False):
            self.assertEqual(self.client.post("/nominate/",self.payload).status_code,403)
    def test_honeypot_and_consent_validation(self):
        payload = {**self.payload,"website":"bot"}
        self.assertContains(self.client.post("/nominate/",payload),"Please leave this field empty")
        payload = {**self.payload,"consent":""}
        self.assertContains(self.client.post("/nominate/",payload),"This field is required")


@override_settings(TEMPLATES=TEMPLATE_SETTINGS,DEBUG=True)
class NomineeResponseSlice(TestCase):
    def setUp(self):
        from awards.models import Outbox,Nomination
        PersistedNominationSlice.setUp(self)
        self.client.post("/nominate/",self.payload)
        self.entry = Nomination.objects.get()
        self.url = Outbox.objects.get(kind="nominee_invitation").context["private_url"].split("http://127.0.0.1:8000")[-1]
        self.complete = dict(action="complete",what_changed="Real change",who_benefited="Our community",how_known="Measured outcomes",will_last="Future plans",category_0="Answer one",category_1="Answer two",category_2="Answer three",contact_permission="on",accuracy_consent="on")
    def test_draft_save_reload_and_completion_are_persistent(self):
        self.assertEqual(self.client.get(self.url).status_code,200)
        self.assertEqual(self.client.post(self.url,{"action":"draft","what_changed":"Draft answer"}).status_code,302)
        self.assertContains(self.client.get(self.url),"Draft answer")
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.status,"nominated")
        self.assertEqual(self.client.post(self.url,self.complete).status_code,302)
        self.entry.refresh_from_db()
        self.assertTrue(self.entry.is_complete)
        self.assertFalse(self.entry.response.publication_consent)
        self.assertIsNotNone(self.entry.response.completed_at)
        from awards.models import Outbox
        self.assertEqual(Outbox.objects.filter(kind="response_receipt").count(),1)
        self.client.post(self.url,self.complete)
        self.assertEqual(Outbox.objects.filter(kind="response_receipt").count(),1)
    def test_complete_requires_all_questions_and_separate_consents(self):
        self.assertContains(self.client.post(self.url,{"action":"complete"}),"This field is required")
        self.entry.refresh_from_db()
        self.assertFalse(self.entry.is_complete)
    def test_bad_expired_and_revoked_tokens_do_not_expose_data(self):
        from django.utils import timezone
        from datetime import timedelta
        self.assertEqual(self.client.get("/nominee/invalid/").status_code,404)
        self.entry.token_expires_at = timezone.now()-timedelta(seconds=1)
        self.entry.save()
        self.assertEqual(self.client.get(self.url).status_code,404)
    def test_decline_is_private_and_revokes_access(self):
        self.assertEqual(self.client.post(self.url,{"action":"decline","confirm_decline":"on"}).status_code,302)
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.status,"declined")
        self.assertIsNone(self.entry.token_digest)
        from awards.models import Outbox
        self.assertEqual(Outbox.objects.filter(kind="decline_note").count(),1)
        self.assertEqual(self.client.get(self.url).status_code,404)
    def test_age_condition_and_configurable_word_limit(self):
        self.category.special_requirement="age"
        self.category.save()
        bad = {**self.complete,"age":15}
        self.assertContains(self.client.post(self.url,bad),"16 and 25")
        self.assertEqual(self.client.post(self.url,{**self.complete,"age":25}).status_code,302)
    def test_partnership_needs_two_contacts_and_quote_permission(self):
        self.category.special_requirement="partners"
        self.category.save()
        self.assertContains(self.client.post(self.url,self.complete),"two partner contacts")
        payload={**self.complete,"partner_contacts":"Partner A | a@example.test\nPartner B | b@example.test","beneficiary_quote":"A quote"}
        self.assertContains(self.client.post(self.url,payload),"permission to use this quote")
        self.assertEqual(self.client.post(self.url,{**payload,"quote_permission":"on"}).status_code,302)
    def test_invalid_links_and_answer_word_limit(self):
        self.edition.response_word_limits={**self.edition.response_word_limits,"what_changed":2}
        self.edition.save()
        self.assertContains(self.client.post(self.url,{**self.complete,"what_changed":"one two three"}),"2 words")
        self.assertContains(self.client.post(self.url,{**self.complete,"evidence_links":"javascript:alert(1)"}),"valid http")
