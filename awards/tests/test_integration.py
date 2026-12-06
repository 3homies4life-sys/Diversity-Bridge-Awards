from django.test import TestCase,override_settings
from django.contrib.auth import get_user_model
from . import test_workflow

@override_settings(DEBUG=True)
class SharedTemplateIntegration(TestCase):
    """Exercise the actual shared base/public templates, not the isolated backend test base."""
    def setUp(self):
        test_workflow.NomineeResponseSlice.setUp(self)
    def test_public_and_private_pages_render_with_real_shared_base(self):
        for url in ["/","/festival/","/awards/","/partner/","/results/","/about/","/privacy/","/nominate/","/staff/login/",self.url]:
            with self.subTest(url=url):
                response=self.client.get(url)
                self.assertEqual(response.status_code,200)
                self.assertContains(response,"Skip to content")
        self.assertContains(self.client.get(self.url),'body class="form-page"')
    def test_organiser_outbox_judge_and_admin_render_with_real_shared_base(self):
        from awards.models import Outbox,JudgeAssignment
        user=get_user_model().objects.create_superuser("shared-template-organiser","shared@example.test","Synthetic-only-W7!x")
        self.client.force_login(user)
        job=Outbox.objects.first()
        for url in ["/staff/","/staff/outbox/",f"/staff/outbox/{job.pk}/",f"/staff/nomination/{self.entry.pk}/","/judge/","/manage/"]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code,200)
        self.assertContains(self.client.get("/staff/"),'tabindex="0" role="region" aria-label="Nominations table"')
        self.assertContains(self.client.get("/staff/outbox/"),'tabindex="0" role="region" aria-label="Email outbox table"')
        self.client.logout()
        self.client.post(self.url,self.complete)
        JudgeAssignment.objects.create(judge=user,category=self.category)
        self.client.force_login(user)
        self.assertContains(self.client.get(f"/judge/{self.entry.pk}/"),"Real change")
