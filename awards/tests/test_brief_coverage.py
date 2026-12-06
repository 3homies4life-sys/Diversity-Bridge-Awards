from django.test import TestCase,override_settings
from django.core.management import call_command
from awards.models import Category,Nomination
from awards.services import anonymise_nomination

@override_settings(DEBUG=True)
class BriefFieldCoverage(TestCase):
    def setUp(self):
        call_command('seed_content',verbosity=0)
        self.category=Category.objects.first()
    def test_nominee_organisation_and_nominator_relationship_are_collected_persisted_and_erased(self):
        response=self.client.get('/nominate/')
        self.assertContains(response,'name="nominee_organisation"')
        self.assertContains(response,'name="nominator_relationship"')
        data=dict(nominee_name='Synthetic brief nominee',nominee_email='brief@example.invalid',nominee_organisation='Synthetic community group',nominator_name='Synthetic brief nominator',nominator_email='brief-nominator@example.invalid',nominator_relationship='Volunteer colleague',category=self.category.pk,what_changed='Synthetic change',who_benefited='Synthetic people',how_known='Synthetic evidence',will_last='Synthetic future',consent='on')
        self.assertEqual(self.client.post('/nominate/',data).status_code,302)
        entry=Nomination.objects.get()
        self.assertEqual(entry.nominee_organisation,'Synthetic community group')
        self.assertEqual(entry.nominator_relationship,'Volunteer colleague')
        from django.contrib.auth import get_user_model
        user=get_user_model().objects.create(username='brief-organiser',is_staff=True,is_superuser=True)
        self.client.force_login(user)
        exported=self.client.get('/staff/export/')
        self.assertContains(exported,'Synthetic community group')
        self.assertContains(exported,'Volunteer colleague')
        anonymise_nomination(entry);entry.refresh_from_db()
        self.assertEqual(entry.nominee_organisation,'')
        self.assertEqual(entry.nominator_relationship,'')

    def test_award_object_images_are_cms_editable_validated_and_safely_public(self):
        from awards.models import SiteContent
        self.assertTrue(hasattr(SiteContent,'story_stone_image'),'Award object imagery is not editable')
        import tempfile
        from io import BytesIO
        from PIL import Image
        from django.forms.models import model_to_dict
        from django.core.files.uploadedfile import SimpleUploadedFile
        from awards.admin import SiteContentEditor
        from .utils import TEST_TEMP_DIR
        with tempfile.TemporaryDirectory(dir=TEST_TEMP_DIR) as directory, override_settings(MEDIA_ROOT=directory):
            site=SiteContent.objects.get()
            data=model_to_dict(site)
            data['story_stone_image_alt']='QA approved concept photograph'
            pixels=BytesIO();Image.new('RGB',(30,20),(90,120,100)).save(pixels,'JPEG')
            form=SiteContentEditor(data=data,files={'story_stone_image':SimpleUploadedFile('concept.jpg',pixels.getvalue(),content_type='image/jpeg')},instance=site)
            self.assertTrue(form.is_valid(),form.errors)
            form.save();site.refresh_from_db()
            self.assertTrue(site.story_stone_image)
            response=self.client.get('/art/story-stone/')
            self.assertEqual(response.status_code,200)
            self.assertEqual(response['Content-Type'],'image/png')
            # Client wraps the stream and resets file_to_stream; retain its file owner.
            stream=response._resource_closers[0].__self__
            b''.join(response.streaming_content)
            # Consumption closes both resources; another close repeats request_finished.
            self.assertTrue(response.closed)
            self.assertTrue(stream.closed)
            self.assertContains(self.client.get('/awards/'),'src="/art/story-stone/"')
            self.assertContains(self.client.get('/awards/'),'QA approved concept photograph')
            self.assertEqual(self.client.get('/art/not-a-permitted-field/').status_code,404)
            bad=SiteContentEditor(data=data,files={'story_stone_image':SimpleUploadedFile('bad.jpg',b'not an image',content_type='image/jpeg')},instance=site)
            self.assertFalse(bad.is_valid())
            self.assertIn('story_stone_image',bad.errors)

