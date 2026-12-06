from django.test import TestCase, TransactionTestCase, Client
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission, Group
from django.core.management import call_command
from awards import models

class PartnerDeleteTests(TestCase):
    def setUp(self):
        self.edition=models.Edition.objects.create(slug='delete-qa',label='Synthetic delete edition',is_current=True)
        self.category=models.Category.objects.create(edition=self.edition,slug='award',name='Synthetic exact award',judging_questions=['One?','Two?','Three?'])
        self.partner=models.Sponsor.objects.create(edition=self.edition,slot_type='category',category=self.category,name='Synthetic exact partner')
        self.user=get_user_model().objects.create_user('synthetic-delete-editor',is_staff=True)
        self.user.user_permissions.set(Permission.objects.filter(content_type__app_label='awards',codename__in=['change_sponsor','delete_sponsor']))
        self.client.force_login(self.user)
        self.url=f'/editor/partners/{self.partner.pk}/delete/'

    def test_confirmed_post_deletes_only_target_audits_and_frees_place(self):
        from awards.editor_forms import PartnerForm
        from django.contrib.admin.models import LogEntry, DELETION
        other=models.Sponsor.objects.create(edition=self.edition,slot_type='headline',name='Synthetic preserved')
        response=self.client.post(self.url,{'confirm':'delete','model':'edition','pk':self.edition.pk})
        self.assertRedirects(response,'/editor/partners/')
        self.assertFalse(models.Sponsor.objects.filter(pk=self.partner.pk).exists())
        self.assertTrue(models.Sponsor.objects.filter(pk=other.pk).exists())
        self.assertTrue(models.Edition.objects.filter(pk=self.edition.pk).exists())
        self.assertTrue(models.Category.objects.filter(pk=self.category.pk).exists())
        self.assertNotContains(self.client.get('/partner/'),self.partner.name)
        self.assertIn(self.category,PartnerForm(initial={'edition':self.edition.pk,'slot_type':'category'}).fields['category'].queryset)
        log=LogEntry.objects.get(action_flag=DELETION)
        self.assertEqual(log.object_id,str(self.partner.pk))
        self.assertEqual(log.user_id,self.user.pk)
        self.assertEqual(log.content_type.model,'sponsor')
        self.assertRedirects(self.client.post(self.url,{'confirm':'delete'}),'/editor/partners/')
        self.assertEqual(LogEntry.objects.count(),1)

    def test_rollback_preserves_logo_and_shared_reference_survives_commit(self):
        import os, tempfile
        from django.test import override_settings
        from django.core.files.base import ContentFile
        from django.db import transaction
        with tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR')) as media, override_settings(MEDIA_ROOT=media):
            self.partner.logo.save('synthetic-delete.png',ContentFile(b'synthetic logo bytes'))
            storage,name=self.partner.logo.storage,self.partner.logo.name
            with self.assertRaises(RuntimeError), self.captureOnCommitCallbacks(execute=True):
                with transaction.atomic():
                    models.Sponsor.objects.get(pk=self.partner.pk).delete()
                    raise RuntimeError('synthetic outer rollback')
            self.assertTrue(storage.exists(name))
            self.assertTrue(models.Sponsor.objects.filter(pk=self.partner.pk).exists())
            shared=models.Supporter.objects.create(edition=self.edition,name='Synthetic shared logo',logo=name)
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(self.url,{'confirm':'delete'})
            self.assertTrue(storage.exists(name))
            self.assertTrue(models.Supporter.objects.filter(pk=shared.pk).exists())
            with self.captureOnCommitCallbacks(execute=True):
                shared.delete()
            self.assertFalse(storage.exists(name))

    def test_confirmation_is_explicit_csrf_and_permissions_are_rechecked(self):
        for data in [{},{'confirm':'no'},{'action':'delete'}]:
            self.assertEqual(self.client.post(self.url,data).status_code,200)
            self.assertTrue(models.Sponsor.objects.filter(pk=self.partner.pk).exists())
        csrf=Client(enforce_csrf_checks=True); csrf.force_login(self.user)
        self.assertEqual(csrf.post(self.url,{'confirm':'delete'}).status_code,403)
        self.assertEqual(self.client.put(self.url).status_code,405)
        self.user.user_permissions.remove(Permission.objects.get(codename='delete_sponsor'))
        self.assertEqual(self.client.post(self.url,{'confirm':'delete'}).status_code,403)
        self.assertNotContains(self.client.get(f'/editor/partners/{self.partner.pk}/'),'Delete partner')
        self.user.user_permissions.clear()
        self.assertEqual(self.client.get(self.url).status_code,403)
        self.client.logout()
        self.assertEqual(self.client.post(self.url,{'confirm':'delete'}).status_code,302)
        self.assertTrue(models.Sponsor.objects.filter(pk=self.partner.pk).exists())
        self.assertEqual(self.client.get(f'/editor/awards/{self.category.pk}/delete/').status_code,404)

    def test_roles_already_include_specific_sponsor_delete_without_private_access(self):
        call_command('setup_roles',verbosity=0)
        first=set(Group.objects.get(name='Awards content editors').permissions.values_list('codename',flat=True))
        self.assertIn('delete_sponsor',first)
        self.assertNotIn('view_nomination',first)
        self.assertNotIn('delete_edition',first)
        call_command('setup_roles',verbosity=0)
        self.assertEqual(first,set(Group.objects.get(name='Awards content editors').permissions.values_list('codename',flat=True)))

    def test_named_confirmation_and_edit_link_never_delete_on_get(self):
        self.assertContains(self.client.get(f'/editor/partners/{self.partner.pk}/'),'Delete partner')
        response=self.client.get(self.url)
        for text in ['Synthetic exact partner','Synthetic exact award','Synthetic delete edition','public name and logo','available again','Cancel','Yes, delete this partner']:
            self.assertContains(response,text)
        self.assertTrue(models.Sponsor.objects.filter(pk=self.partner.pk).exists())


class PartnerDeleteCommitTests(TransactionTestCase):
    def test_real_commit_cleanup_and_outer_rollback_keep_audit_atomic(self):
        import os, tempfile
        from django.test import override_settings
        from django.core.files.base import ContentFile
        from django.db import transaction
        from django.contrib.admin.models import LogEntry
        with tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR')) as media, override_settings(MEDIA_ROOT=media):
            edition=models.Edition.objects.create(slug='commit-delete',label='Synthetic commit edition',is_current=True)
            partner=models.Sponsor.objects.create(edition=edition,slot_type='headline',name='Synthetic committed delete')
            partner.logo.save('commit.png',ContentFile(b'synthetic bytes'))
            name,storage=partner.logo.name,partner.logo.storage
            user=get_user_model().objects.create_superuser('synthetic-commit',password=None)
            self.client.force_login(user)
            url=f'/editor/partners/{partner.pk}/delete/'
            with self.assertRaises(RuntimeError):
                with transaction.atomic():
                    self.assertEqual(self.client.post(url,{'confirm':'delete'}).status_code,302)
                    self.assertTrue(storage.exists(name))
                    raise RuntimeError('synthetic rollback')
            self.assertTrue(models.Sponsor.objects.filter(pk=partner.pk).exists())
            self.assertTrue(storage.exists(name))
            self.assertFalse(LogEntry.objects.exists())
            self.assertEqual(self.client.post(url,{'confirm':'delete'}).status_code,302)
            self.assertFalse(storage.exists(name))
            self.assertFalse(models.Sponsor.objects.exists())
            self.assertEqual(LogEntry.objects.count(),1)
