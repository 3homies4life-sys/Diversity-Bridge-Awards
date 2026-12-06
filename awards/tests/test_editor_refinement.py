"""Topic 3: public-content fields, safe artwork and least-privilege regression."""
import io
import tempfile
from pathlib import Path
from django.test import TestCase, override_settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image
from awards.models import SiteContent


class EditorRefinementTests(TestCase):
    def setUp(self):
        call_command('seed_content', verbosity=0)
        call_command('setup_roles', verbosity=0)
        self.user = get_user_model().objects.create_user('topic3-synthetic', is_staff=True)
        self.user.groups.add(Group.objects.get(name='Awards content editors'))
        self.client.force_login(self.user)
        self.site = SiteContent.objects.get(pk=1)

    def payload(self, section):
        form = self.client.get(f'/editor/{section}/1/').context['form']
        return {field.name: field.value() if field.value() is not None else '' for field in form if getattr(field.field.widget, 'input_type', '') != 'file'}

    def image(self):
        data = io.BytesIO()
        Image.new('RGB', (20, 20), 'navy').save(data, 'PNG')
        return SimpleUploadedFile('synthetic.png', data.getvalue(), content_type='image/png')

    def test_contact_social_address_controls_propagate_and_reject_unsafe_urls(self):
        data = self.payload('contact')
        fields = self.client.get('/editor/contact/1/').context['form'].fields
        for name in ['postal_address', 'charity_website_url', 'youtube_url', 'facebook_url', 'linkedin_url', 'x_url', 'instagram_url']:
            self.assertIn(name, fields)
            data[name] = 'https://example.com/synthetic' if name.endswith('_url') else 'Synthetic public office'
        data.update(phone='07700 900123', contact_email='synthetic@example.invalid')
        self.assertEqual(self.client.post('/editor/contact/1/', data).status_code, 302)
        self.site.refresh_from_db()
        self.assertEqual(self.site.postal_address, 'Synthetic public office')
        for url in ['/', '/about/']:
            response = self.client.get(url)
            self.assertContains(response, 'https://example.com/synthetic')
            self.assertContains(response, 'tel:+447700900123')
        data['youtube_url'] = 'javascript:alert(1)'
        self.assertEqual(self.client.post('/editor/contact/1/', data).status_code, 200)
        self.site.refresh_from_db()
        self.assertEqual(self.site.youtube_url, 'https://example.com/synthetic')
        data.update(youtube_url='', phone='masked ****')
        self.assertEqual(self.client.post('/editor/contact/1/', data).status_code, 302)
        response = self.client.get('/about/')
        self.assertNotContains(response, 'aria-label="YouTube"')
        self.assertNotContains(response, 'tel:masked')
        self.assertNotContains(response, 'tel:+447****6053')

    def test_editor_explains_scope_and_save_and_default_role_stays_public_only(self):
        response = self.client.get('/editor/artwork/1/')
        self.assertContains(response, 'Changes are not saved automatically')
        self.assertContains(response, 'Captions describe the image')
        self.assertContains(response, 'Story Stone — front view')
        self.assertContains(response, 'Save and view page')
        help_page = self.client.get('/editor/help/')
        self.assertContains(help_page, 'Social profile links')
        self.assertContains(help_page, 'five award views')
        for url in ['/editor/editions/', '/editor/results/', '/manage/awards/nomination/', '/manage/awards/edition/', '/staff/nomination/1/', '/staff/outbox/', '/staff/export/']:
            self.assertIn(self.client.get(url).status_code, [403, 404], url)
        self.assertRedirects(self.client.get('/staff/'), '/judge/')
        data = self.payload('contact')
        data.update(contact_email='safe@example.invalid', nominations_open='on', is_superuser='on', results_stage='winners')
        self.assertEqual(self.client.post('/editor/contact/1/', data).status_code, 302)
        from awards.models import Edition
        self.assertFalse(Edition.objects.get(is_current=True).nominations_open)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_superuser)
        self.assertFalse(self.user.has_perm('awards.change_nomination'))
        self.assertFalse(self.user.has_perm('awards.change_edition'))
        self.assertFalse(self.user.has_perm('awards.change_result'))

    def test_new_front_uploads_reject_invalid_images_and_require_alternative_text(self):
        for prefix in ['story_stone_front', 'keystone_front']:
            with self.subTest(view=prefix):
                data = self.payload('artwork')
                data[prefix + '_image'] = SimpleUploadedFile('unsafe.svg', b'<svg onload="alert(1)"/>', content_type='image/svg+xml')
                data[prefix + '_image_alt'] = 'Synthetic view'
                self.assertContains(self.client.post('/editor/artwork/1/', data), 'Upload a valid image')
                data[prefix + '_image'] = self.image()
                data[prefix + '_image_alt'] = ''
                self.assertContains(self.client.post('/editor/artwork/1/', data), 'Describe the image')
                self.site.refresh_from_db()
                self.assertFalse(getattr(self.site, prefix + '_image'))

    def test_front_views_and_captions_save_to_public_page_with_fixed_safety_labels(self):
        fields = self.client.get('/editor/artwork/1/').context['form'].fields
        for prefix in ['story_stone_front', 'keystone_front']:
            self.assertIn(prefix + '_image', fields)
            self.assertIn(prefix + '_image_alt', fields)
        for name in ['bridge_scene', 'story_stone', 'story_stone_front', 'keystone', 'keystone_front']:
            self.assertIn(name + '_caption', fields)
        import os
        with tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR')) as root, override_settings(MEDIA_ROOT=root):
            payload = self.payload('artwork')
            payload.update(story_stone_front_image=self.image(), story_stone_front_image_alt='Synthetic front view', story_stone_front_caption='Synthetic front caption')
            self.assertEqual(self.client.post('/editor/artwork/1/', payload).status_code, 302)
            self.site.refresh_from_db()
            self.assertEqual(self.site.story_stone_front_caption, 'Synthetic front caption')
            response = self.client.get('/awards/')
            self.assertContains(response, '/art/story-stone-front/')
            self.assertContains(response, 'Synthetic front caption')
            self.assertContains(response, 'Design concept: the wording shown is an example.')
            self.assertContains(response, 'Synthetic front view')
            image = self.client.get('/art/story-stone-front/')
            self.assertEqual(image.status_code, 200)
            self.assertEqual(image['Content-Type'], 'image/png')
            b''.join(image.streaming_content)
            self.assertEqual(self.client.get('/art/private/').status_code, 404)
            self.assertEqual(self.client.get('/not-public/' + self.site.story_stone_front_image.name).status_code, 404)
            payload = self.payload('artwork')
            payload.update(story_stone_front_image_alt='')
            self.assertContains(self.client.post('/editor/artwork/1/', payload), 'Describe the image')
            self.site.refresh_from_db()
            self.assertEqual(self.site.story_stone_front_image_alt, 'Synthetic front view')
            payload = self.payload('artwork')
            payload['story_stone_front_image-clear'] = 'on'
            self.assertEqual(self.client.post('/editor/artwork/1/', payload).status_code, 302)
            response = self.client.get('/awards/')
            self.assertContains(response, 'story-stone-front-1600.jpg')
            self.assertNotContains(response, '/art/story-stone-front/')
