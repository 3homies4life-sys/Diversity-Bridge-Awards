"""Synthetic regression coverage for the five exact brief omissions."""
import io
from django.core.management import call_command
from django.test import TestCase, override_settings
from awards.models import Edition, EmailTemplate, SiteContent, Outbox
from awards.mailing import DEFAULT_EMAILS, render_email
from awards.services import mail_context
from . import test_workflow


@override_settings(DEBUG=True)
class BriefStoryEditingTests(TestCase):
    STORY_FIELDS = ('award_story_eyebrow', 'award_story_heading', 'award_story_intro',
                    'story_stone_eyebrow', 'story_stone_heading', 'keystone_eyebrow',
                    'keystone_heading', 'award_concept_note')

    def setUp(self):
        call_command('seed_content', stdout=io.StringIO())

    def test_whole_award_story_copy_is_cms_editable_and_escaped(self):
        from awards.admin import SiteContentEditor
        site = SiteContent.objects.get()
        fields = SiteContentEditor(instance=site).fields
        for index, name in enumerate(self.STORY_FIELDS):
            self.assertIn(name, fields, name + ' must be editable')
            setattr(site, name, f'QA story {index} <script>unsafe</script>')
        site.save()
        response = self.client.get('/awards/')
        for index in range(len(self.STORY_FIELDS)):
            self.assertContains(response, f'QA story {index} &lt;script&gt;unsafe&lt;/script&gt;')
        self.assertNotContains(response, 'Final materials and design await client approval.')
        call_command('seed_content', stdout=io.StringIO())
        site.refresh_from_db()
        self.assertTrue(all(getattr(site, name).startswith('QA story') for name in self.STORY_FIELDS))

    def test_bridge_artwork_is_sanitised_fixed_route_and_clearable(self):
        import tempfile
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.forms.models import model_to_dict
        from awards.admin import SiteContentEditor
        from .utils import TEST_TEMP_DIR
        self.assertIn('bridge_scene_image', SiteContentEditor().fields, 'Bridge artwork must be editable')
        with tempfile.TemporaryDirectory(dir=TEST_TEMP_DIR) as directory, override_settings(MEDIA_ROOT=directory):
            site = SiteContent.objects.get()
            data = model_to_dict(site)
            data['bridge_scene_image_alt'] = 'QA bridge drawing description'
            pixels = io.BytesIO()
            Image.new('RGB', (30, 20), (90, 120, 100)).save(pixels, 'JPEG', comment=b'private metadata removed')
            image = SimpleUploadedFile('concept.jpg', pixels.getvalue(), content_type='image/jpeg')
            form = SiteContentEditor(data=data, files={'bridge_scene_image':image}, instance=site)
            self.assertTrue(form.is_valid(), form.errors)
            form.save()
            response = self.client.get('/art/bridge-scene/')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response['Content-Type'], 'image/png')
            encoded = b''.join(response.streaming_content)
            self.assertTrue(response.closed)
            self.assertTrue(encoded.startswith(b'\x89PNG'))
            self.assertNotIn(b'private metadata', encoded)
            self.assertContains(self.client.get('/awards/'), 'src="/art/bridge-scene/"')
            self.assertContains(self.client.get('/awards/'), 'QA bridge drawing description')
            self.assertEqual(self.client.get('/art/private/').status_code, 404)
            self.assertEqual(self.client.get('/not-public/' + site.bridge_scene_image.name).status_code, 404)
            data['bridge_scene_image-clear'] = 'on'
            form = SiteContentEditor(data=data, instance=site)
            self.assertTrue(form.is_valid(), form.errors)
            form.save()
            self.assertEqual(self.client.get('/art/bridge-scene/').status_code, 404)
            self.assertContains(self.client.get('/awards/'), '/static/img/awards/awards-set-1600.jpg')

    def test_bridge_artwork_rejects_bad_images_missing_or_overlong_alt(self):
        from awards.admin import SiteContentEditor
        from django.forms.models import model_to_dict
        from django.core.files.uploadedfile import SimpleUploadedFile
        self.assertIn('bridge_scene_image', SiteContentEditor().fields, 'Bridge artwork must be editable')
        data = model_to_dict(SiteContent.objects.get())
        for alt in ('', 'x' * 251):
            from PIL import Image
            pixels = io.BytesIO(); Image.new('RGB', (8, 8)).save(pixels, 'PNG')
            form = SiteContentEditor(data={**data, 'bridge_scene_image_alt':alt}, files={'bridge_scene_image':SimpleUploadedFile('a.png', pixels.getvalue(), content_type='image/png')})
            self.assertFalse(form.is_valid())
            self.assertIn('bridge_scene_image_alt', form.errors)
        form = SiteContentEditor(data={**data, 'bridge_scene_image_alt':'Bridge'}, files={'bridge_scene_image':SimpleUploadedFile('a.jpg', b'not an image', content_type='image/jpeg')})
        self.assertFalse(form.is_valid())
        self.assertIn('bridge_scene_image', form.errors)

    def test_awards_dress_code_is_editable_beside_tickets_and_existing_locations(self):
        from awards.models import Event
        from django.contrib import admin
        event = Event.objects.get(kind='awards')
        self.assertIn('dress_code', [field.name for field in Event._meta.fields], 'Dress code must be editable')
        phrase = 'black tie, or your own tradition’s finest. Kilts, agbada, saris and gele all welcome.'
        self.assertEqual(event.dress_code, phrase)
        event.dress_code = 'QA approved dress code <unsafe>'
        event.save()
        response = self.client.get('/awards/')
        html = response.content.decode()
        ticket_section = html.split('id="tickets"', 1)[1].split('</section>', 1)[0]
        self.assertIn('QA approved dress code &lt;unsafe&gt;', ticket_section)
        self.assertEqual(html.count('QA approved dress code &lt;unsafe&gt;'), 3)
        call_command('seed_content', stdout=io.StringIO())
        event.refresh_from_db()
        self.assertEqual(event.dress_code, 'QA approved dress code <unsafe>')
        self.assertTrue(Event._meta.get_field('dress_code').help_text)

    def test_category_menu_uses_correct_display_plural_only(self):
        from awards.models import Category
        self.assertEqual(str(Category._meta.verbose_name_plural), 'Categories')
        self.assertEqual(Category.objects.count(), 10)
        self.assertTrue(all(len(category.judging_questions) == 3 for category in Category.objects.all()))

    def test_multiline_story_heading_native_crlf_saves_as_original_lf(self):
        from awards.admin import SiteContentEditor
        from django.forms.models import model_to_dict
        site = SiteContent.objects.get()
        form = SiteContentEditor(data={**model_to_dict(site), 'award_story_heading':'Nine stones.\r\nOne keystone.'}, instance=site)
        self.assertTrue(form.is_valid(), form.errors)
        form.save(); site.refresh_from_db()
        self.assertEqual(site.award_story_heading, 'Nine stones.\nOne keystone.')

    def test_latest_supplied_story_wording_is_seeded_without_old_material_conflict(self):
        # The client explicitly replaced the earlier granite/oak bridge-drawing copy.
        site = SiteContent.objects.get()
        self.assertTrue(hasattr(site, 'award_story_heading'), 'Story heading needs a CMS field')
        self.assertEqual(site.award_story_heading, 'Made from the Granite City')
        response = self.client.get('/awards/')
        self.assertContains(response, 'Made from the Granite City')
        self.assertContains(response, 'The awards themselves')
        self.assertContains(response, 'Design concept')
        self.assertNotContains(response, 'Final materials and design await client approval.')
        self.assertContains(response, 'Every bridge is built stone by stone')
        self.assertContains(response, 'The stone that holds the arch together')


@override_settings(DEBUG=True)
class BriefEmailDetailsTests(TestCase):
    def setUp(self):
        test_workflow.NomineeResponseSlice.setUp(self)

    def test_completion_receipt_has_editable_judging_timing_and_honest_default(self):
        subject, body = DEFAULT_EMAILS['response_receipt']
        self.assertIn('{judging_timing}', body)
        template = EmailTemplate(subject=subject, body=body)
        self.assertIn('Judging timing is still to be confirmed.', render_email(template, mail_context(self.entry))[1])
        self.edition.judging_timing = 'QA approved judging window, synthetic only.'
        self.edition.save()
        self.assertEqual(self.client.post(self.url, self.complete).status_code, 302)
        job = Outbox.objects.get(kind='response_receipt')
        self.assertIn('QA approved judging window', render_email(template, job.context)[1])
        self.assertEqual(job.state, 'queued')
        self.assertFalse(self.entry.response.publication_consent)

    def test_old_queued_context_uses_pending_timing_not_empty_or_invented_date(self):
        template = EmailTemplate(subject='Receipt', body='{judging_timing}')
        self.assertIn('Judging timing is still to be confirmed.', render_email(template, {})[1])
        self.assertIn('Judging timing is still to be confirmed.', render_email(template, {'judging_timing':'  '})[1])

    def test_finalist_news_has_editable_showcase_details_and_remains_private(self):
        from awards.services import transition_status
        subject, body = DEFAULT_EMAILS['finalist_news']
        self.assertIn('{festival_showcase_details}', body)
        template = EmailTemplate(subject=subject, body=body)
        self.assertIn('Festival showcase arrangements are still to be confirmed.', render_email(template, {})[1])
        self.edition.festival_showcase_details = 'QA private Festival showcase instructions.'
        self.edition.save()
        self.client.post(self.url, self.complete)
        self.entry.refresh_from_db()
        transition_status(self.entry, 'shortlisted')
        transition_status(self.entry, 'finalist')
        job = Outbox.objects.get(kind='finalist_news')
        self.assertIn('QA private Festival showcase instructions.', render_email(template, job.context)[1])
        self.assertEqual(job.state, 'queued')
        self.assertNotContains(self.client.get('/results/'), 'Synthetic nominee')
        self.assertFalse(self.entry.response.publication_consent)

    def test_stock_email_upgrade_preserves_customised_templates(self):
        import importlib.util
        from django.apps import apps
        from django.db import connection
        name = 'awards.migrations.0010_upgrade_stock_email_details'
        self.assertIsNotNone(importlib.util.find_spec(name), 'Existing stock email templates need a safe upgrade')
        upgrade = __import__(name, fromlist=['upgrade_stock_email_details'])
        for key, (_, old_body) in upgrade.OLD_EMAILS.items():
            EmailTemplate.objects.update_or_create(key=key, defaults={'subject':DEFAULT_EMAILS[key][0], 'body':old_body})
        upgrade.upgrade_stock_email_details(apps, type('Editor', (), {'connection':connection})())
        for key in upgrade.OLD_EMAILS:
            # Historical migration 0010 has frozen copy; later stock upgrades are separate.
            self.assertEqual(EmailTemplate.objects.get(key=key).body, upgrade.NEW_EMAILS[key])
        EmailTemplate.objects.filter(key='response_receipt').update(body='Client-approved custom copy.')
        EmailTemplate.objects.filter(key='finalist_news').update(subject='Client custom subject')
        upgrade.upgrade_stock_email_details(apps, type('Editor', (), {'connection':connection})())
        call_command('seed_content', stdout=io.StringIO())
        self.assertEqual(EmailTemplate.objects.get(key='response_receipt').body, 'Client-approved custom copy.')
        self.assertEqual(EmailTemplate.objects.get(key='finalist_news').subject, 'Client custom subject')

    def test_placeholder_attribute_access_remains_rejected(self):
        with self.assertRaises(ValueError):
            render_email(EmailTemplate(subject='Receipt', body='{judging_timing.__class__}'), {})
