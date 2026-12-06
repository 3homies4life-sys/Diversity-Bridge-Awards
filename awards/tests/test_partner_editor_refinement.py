"""Partner creation and recovery regressions. All records are synthetic."""
from django.test import TestCase
from awards import models
from awards.editor_forms import PartnerForm


class PartnerEditorRefinementTests(TestCase):
    def setUp(self):
        self.edition = models.Edition.objects.create(slug='partner-qa', label='Synthetic current', is_current=True)
        self.other = models.Edition.objects.create(slug='partner-other', label='Synthetic other', is_current=False)
        self.awards = [models.Category.objects.create(edition=self.edition, slug=f'award-{i}', name=f'Award {i}', position=i, judging_questions=['One?', 'Two?', 'Three?']) for i in range(1, 11)]
        self.keystone = models.Category.objects.create(edition=self.edition, slug='keystone', name='Lifetime Keystone', position=11, object_type='keystone', judging_questions=['One?', 'Two?', 'Three?'])
        self.foreign = models.Category.objects.create(edition=self.other, slug='other', name='Other edition award', judging_questions=['One?', 'Two?', 'Three?'])

    def payload(self, **changes):
        return dict({'edition': self.edition.pk, 'slot_type': 'category', 'category': '', 'name': 'Synthetic partner', 'link': ''}, **changes)

    def test_blank_category_has_task_specific_error(self):
        form = PartnerForm(self.payload())
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors['category'], ['Choose the award this partner supports.'])

    def test_choices_follow_edition_award_order_and_occupancy_preserve_edit(self):
        occupied = models.Sponsor.objects.create(edition=self.edition, slot_type='category', category=self.awards[2], name='Existing category partner')
        models.Sponsor.objects.create(edition=self.edition, slot_type='headline', name='Existing headline')
        self.assertEqual(PartnerForm(instance=models.Sponsor()).initial['edition'], self.edition.pk)
        form = PartnerForm(initial={'edition': self.edition.pk, 'slot_type': 'category'})
        self.assertEqual(list(form.fields['category'].queryset), [c for c in self.awards[:9] if c != self.awards[2]])
        self.assertNotIn('headline', dict(form.fields['slot_type'].choices))
        editing = PartnerForm(instance=occupied)
        self.assertIn(occupied.category, editing.fields['category'].queryset)
        self.assertTrue(PartnerForm(self.payload(category=occupied.category_id), instance=occupied).is_valid())
        other = PartnerForm(initial={'edition': self.other.pk, 'slot_type': 'category'})
        self.assertEqual(list(other.fields['category'].queryset), [self.foreign])

    def test_occupied_slot_errors_are_actionable_not_constraint_names(self):
        models.Sponsor.objects.create(edition=self.edition, slot_type='headline', name='Existing headline')
        form = PartnerForm(self.payload(slot_type='headline'))
        self.assertFalse(form.is_valid())
        self.assertIn('Edit the existing partner', str(form.errors))
        self.assertNotIn('one_named_sponsor_slot', str(form.errors))

    def test_editor_explains_dependent_choices_and_multipart_recovery(self):
        from django.contrib.auth import get_user_model
        user = get_user_model().objects.create_superuser('synthetic-partner-admin', password=None)
        self.client.force_login(user)
        response = self.client.get('/editor/partners/new/')
        self.assertContains(response, 'Headline covers both days and the Lifetime Keystone')
        self.assertContains(response, 'partner-choices')
        self.assertContains(response, 'Update placement choices')
        response = self.client.post('/editor/partners/new/', self.payload())
        self.assertContains(response, 'choose the image file again')
        self.assertContains(response, 'Choose the award this partner supports')

    def test_slot_taken_after_form_loaded_still_has_friendly_error(self):
        form = PartnerForm(self.payload(slot_type='headline'))
        models.Sponsor.objects.create(edition=self.edition, slot_type='headline', name='Concurrent synthetic')
        self.assertFalse(form.is_valid())
        self.assertNotIn('one_named_sponsor_slot', str(form.errors))
        self.assertIn('Edit the existing partner', str(form.errors))

    def test_database_collision_returns_recoverable_form(self):
        from django.contrib.auth import get_user_model
        from unittest.mock import patch
        from django.db import IntegrityError
        user = get_user_model().objects.create_superuser('synthetic-race-admin', password=None)
        self.client.force_login(user)
        with patch.object(PartnerForm, 'save', side_effect=IntegrityError('UNIQUE constraint failed: awards_sponsor.edition_id, awards_sponsor.slot_type')):
            response = self.client.post('/editor/partners/new/', self.payload(slot_type='headline'))
        self.assertContains(response, 'Edit the existing partner')
        self.assertNotContains(response, 'UNIQUE constraint')
        self.assertEqual(models.Sponsor.objects.count(), 0)

    def login_editor(self):
        from django.contrib.auth import get_user_model
        user = get_user_model().objects.create_superuser('synthetic-partner-http', password=None)
        self.client.force_login(user)

    @staticmethod
    def logo_upload():
        from io import BytesIO
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        stream = BytesIO()
        Image.new('RGB', (300, 50), '#171e4b').save(stream, 'PNG')
        return SimpleUploadedFile('synthetic.png', stream.getvalue(), content_type='image/png')

    def test_server_rejects_cross_edition_keystone_tenth_and_malformed_awards(self):
        for value in [self.foreign.pk, self.keystone.pk, self.awards[9].pk, 'not-an-id', 99999999]:
            with self.subTest(value=value):
                form = PartnerForm(self.payload(category=value))
                self.assertFalse(form.is_valid())
                self.assertIn('category', form.errors)
        for placement in ['festival', '<script>', 'unknown']:
            self.assertFalse(PartnerForm(self.payload(slot_type=placement)).is_valid())
        self.assertFalse(PartnerForm(self.payload(slot_type='headline', category=self.awards[0].pk)).is_valid())
        self.assertEqual(models.Sponsor.objects.count(), 0)

    def test_occupied_category_not_offered_but_existing_edit_remains_valid(self):
        record = models.Sponsor.objects.create(edition=self.edition, slot_type='category', category=self.awards[0], name='Existing')
        form = PartnerForm(self.payload(category=record.category_id))
        self.assertFalse(form.is_valid())
        self.assertIn('Edit the existing partner', str(form.errors))
        self.assertNotIn('one_sponsor_per_category', str(form.errors))
        self.assertTrue(PartnerForm(self.payload(category=record.category_id), instance=record).is_valid())
        headline = models.Sponsor.objects.create(edition=self.edition, slot_type='headline', name='Headline existing')
        self.assertTrue(PartnerForm(self.payload(slot_type='headline'), instance=headline).is_valid())

    def test_nojs_refresh_changes_options_without_saving_and_preserves_text(self):
        self.login_editor()
        response = self.client.post('/editor/partners/new/', self.payload(edition=self.other.pk, slot_type='category', category=self.awards[0].pk, action='refresh_choices'))
        self.assertContains(response, 'Choices updated; nothing saved yet.')
        self.assertFalse(response.context['form'].errors)
        self.assertEqual(response.context['form']['name'].value(), 'Synthetic partner')
        self.assertEqual(list(response.context['form'].fields['category'].queryset), [self.foreign])
        self.assertEqual(response.context['form']['category'].value(), '')
        self.assertEqual(models.Sponsor.objects.count(), 0)
        response = self.client.post('/editor/partners/new/', self.payload(edition=self.other.pk, slot_type='headline', category=self.foreign.pk, action='refresh_choices'))
        self.assertFalse(response.context['form'].category_visible)
        self.assertEqual(response.context['form']['category'].value(), '')

    def test_add_logo_public_readback_and_invalid_edit_preserves_image(self):
        import os, tempfile
        from pathlib import Path
        from django.test import override_settings
        self.login_editor()
        with tempfile.TemporaryDirectory(prefix='partner-editor-', dir=os.environ.get('TMPDIR')) as media, override_settings(MEDIA_ROOT=media):
            response = self.client.post('/editor/partners/new/', self.payload(slot_type='headline', logo=self.logo_upload(), action='view'))
            self.assertRedirects(response, '/partner/')
            record = models.Sponsor.objects.get()
            name, image_bytes = record.logo.name, Path(record.logo.path).read_bytes()
            self.assertTrue(image_bytes.startswith(b'\x89PNG'))
            self.assertContains(self.client.get('/partner/'), record.logo_url)
            response = self.client.get(record.logo_url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(b''.join(response.streaming_content), image_bytes)
            for update in [{'logo': self.logo_upload()}, {'logo-clear': 'on'}]:
                response = self.client.post(f'/editor/partners/{record.pk}/', self.payload(slot_type='category', **update))
                self.assertContains(response, 'choose the image file again')
                record.refresh_from_db()
                self.assertEqual(record.logo.name, name)
                self.assertEqual(Path(record.logo.path).read_bytes(), image_bytes)
                self.assertEqual(record.slot_type, 'headline')
            response = self.client.post(f'/editor/partners/{record.pk}/', self.payload(slot_type='headline', name='Corrected partner'))
            self.assertEqual(response.status_code, 302)
            record.refresh_from_db()
            self.assertEqual(record.logo.name, name)
            self.assertEqual(record.name, 'Corrected partner')
            self.assertEqual(self.client.get('/not-public/' + record.logo.name).status_code, 404)

    def test_invalid_add_then_corrected_multipart_reselection(self):
        import os, tempfile
        from django.test import override_settings
        self.login_editor()
        with tempfile.TemporaryDirectory(prefix='partner-recovery-', dir=os.environ.get('TMPDIR')) as media, override_settings(MEDIA_ROOT=media):
            response = self.client.post('/editor/partners/new/', self.payload(logo=self.logo_upload()))
            self.assertContains(response, 'Choose the award this partner supports')
            self.assertEqual(models.Sponsor.objects.count(), 0)
            response = self.client.post('/editor/partners/new/', self.payload(category=self.awards[0].pk, logo=self.logo_upload()))
            self.assertEqual(response.status_code, 302)
            self.assertTrue(models.Sponsor.objects.get().logo)

    def test_sql_uniqueness_still_enforced(self):
        from django.db import IntegrityError, transaction
        for slot, category in [('headline', None), ('category', self.awards[0])]:
            models.Sponsor.objects.create(edition=self.edition, slot_type=slot, category=category, name='Existing SQL')
            with self.assertRaises(IntegrityError), transaction.atomic():
                models.Sponsor.objects.create(edition=self.edition, slot_type=slot, category=category, name='Duplicate SQL')
        self.assertEqual(models.Sponsor.objects.count(), 2)
