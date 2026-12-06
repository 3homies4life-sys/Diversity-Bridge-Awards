"""Protected content editing acceptance tests; synthetic users only."""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from awards.models import SiteContent


class FriendlyEditorTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('synthetic-editor', is_staff=True)
        self.site = SiteContent.objects.create(brand_name='Synthetic bridge')

    def grant(self, codename):
        self.user.user_permissions.add(Permission.objects.get(codename=codename, content_type__app_label='awards'))
        self.client.force_login(self.user)

    def test_protected_plain_english_content_screen(self):
        response = self.client.get('/editor/')
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith('/editor/login/'))
        self.client.force_login(self.user)
        self.assertEqual(self.client.get('/editor/').status_code, 403)
        self.grant('change_sitecontent')
        response = self.client.get('/editor/')
        self.assertContains(response, 'Website editor')
        self.assertContains(response, 'Public wording')
        self.assertNotContains(response, '/staff/')
        self.assertEqual(response['Referrer-Policy'], 'same-origin')
        self.assertIn('no-store', response['Cache-Control'])
        self.assertIn('noindex', response['X-Robots-Tag'])

    def test_wording_native_save_field_errors_and_safe_return(self):
        self.grant('change_sitecontent')
        from django.test import Client
        secure = Client(enforce_csrf_checks=True)
        secure.force_login(self.user)
        url = '/editor/wording/1/'
        response = secure.get(url)
        self.assertContains(response, 'Save and view page')
        self.assertEqual(secure.post(url, {'brand_name': 'Changed'}).status_code, 403)
        import re
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', response.content.decode()).group(1)
        payload = {field.name: field.value() if field.value() is not None else '' for field in response.context['form']}
        payload.update(csrfmiddlewaretoken=token, hero_title='Synthetic public heading', action='view', next='https://evil.example/')
        saved = secure.post(url, payload, HTTP_ORIGIN='http://testserver')
        self.assertEqual(saved.status_code, 302)
        self.assertEqual(saved.url, '/')
        self.site.refresh_from_db()
        self.assertEqual(self.site.hero_title, 'Synthetic public heading')
        self.assertContains(self.client.get('/'), 'Synthetic public heading')
        self.assertEqual(secure.post(url, payload, HTTP_ORIGIN='null').status_code, 403)
        self.assertEqual(self.client.get('/editor/nomination/1/').status_code, 404)
        self.assertEqual(self.client.get('/editor/wording/new/').status_code, 404)

    def test_model_permission_is_checked_on_each_screen(self):
        self.grant('change_sitecontent')
        self.assertEqual(self.client.get('/editor/events/').status_code, 403)
        self.assertEqual(self.client.post('/editor/events/1/', {}).status_code, 403)

    def test_grouped_event_programme_and_questions(self):
        from awards.models import Edition, Event, Category, ProgrammeItem
        edition = Edition.objects.create(slug='synthetic', label='Synthetic year', is_current=True)
        event = Event.objects.create(edition=edition, kind='festival', title='Synthetic festival')
        category = Category.objects.create(edition=edition, slug='synthetic', name='Synthetic award', judging_questions=['One?', 'Two?', 'Three?'])
        item = ProgrammeItem.objects.create(event=event, time_label='To be confirmed', title='Synthetic programme')
        self.client.force_login(self.user)
        self.user.user_permissions.add(*Permission.objects.filter(content_type__app_label='awards', codename__in=['change_event', 'change_category', 'change_programmeitem']))
        for section in ['events', 'programme', 'awards']:
            self.assertEqual(self.client.get(f'/editor/{section}/').status_code, 200)
        url = f'/editor/events/{event.pk}/'
        payload = {'edition': edition.pk, 'kind': 'festival', 'title': 'Festival with new details', 'event_date': '', 'venue': 'Synthetic venue', 'dress_code': '', 'access_details': 'Step-free entry', 'price_label': 'To be confirmed', 'ticket_provider': 'none', 'provider_event_id': '', 'ticket_sales_open': ''}
        response = self.client.post(url, payload)
        self.assertEqual(response.status_code, 302)
        event.refresh_from_db()
        self.assertIsNone(event.event_date)
        self.assertEqual(event.venue, 'Synthetic venue')
        payload.update(ticket_provider='eventbrite', provider_event_id='<iframe>bad</iframe>', ticket_sales_open='on')
        response = self.client.post(url, payload)
        self.assertContains(response, 'not a URL or embed code')
        event.refresh_from_db()
        self.assertFalse(event.ticket_sales_open)
        qurl = f'/editor/awards/{category.pk}/'
        response = self.client.get(qurl)
        self.assertNotContains(response, 'name="judging_questions"')
        self.assertNotContains(response, 'name="question_word_limits"')
        payload = {field.name: field.value() if field.value() is not None else '' for field in response.context['form']}
        payload.update(question_1='Changed question?', question_2='Second?', question_3='Third?', question_limit_1=123, question_limit_2=124, question_limit_3=125)
        self.assertEqual(self.client.post(qurl, payload).status_code, 302)
        category.refresh_from_db()
        self.assertEqual(category.judging_questions[0], 'Changed question?')
        self.assertEqual(category.question_word_limits, [123, 124, 125])
        payload['question_limit_1'] = 0
        self.assertContains(self.client.post(qurl, payload), 'greater than or equal to 1')
        payload.update(question_limit_1=123, question_1='')
        self.assertContains(self.client.post(qurl, payload), 'This field is required')
        category.refresh_from_db()
        self.assertEqual(category.judging_questions[0], 'Changed question?')

    def test_contact_welcome_and_public_artwork(self):
        self.grant('change_sitecontent')
        response = self.client.post('/editor/contact/1/', {'welcome_note': 'Synthetic welcome', 'welcome_lines': 'Gaelic | Fàilte\nEnglish | Welcome', 'contact_email': 'synthetic@example.invalid', 'phone': '', 'charity_number': ''})
        self.assertEqual(response.status_code, 302)
        self.site.refresh_from_db()
        self.assertEqual(self.site.welcome_languages, [['Gaelic', 'Fàilte'], ['English', 'Welcome']])
        self.assertContains(self.client.post('/editor/contact/1/', {'welcome_lines': 'bad row'}), 'language | welcome')
        from django.core.files.uploadedfile import SimpleUploadedFile
        fake = SimpleUploadedFile('unsafe.svg', b'<svg onload="alert(1)"/>', content_type='image/svg+xml')
        response = self.client.post('/editor/artwork/1/', {'bridge_scene_image': fake, 'bridge_scene_image_alt': 'Synthetic art'})
        self.assertContains(response, 'Upload a valid image')

    def result_fixture(self, *, approved=False, consent=False, stage='pending'):
        from awards.models import Edition, Category, Nomination, NomineeResponse, Result
        from django.utils import timezone
        edition = Edition.objects.create(slug='synthetic', label='Synthetic year', results_stage=stage)
        category = Category.objects.create(edition=edition, slug='synthetic', name='Synthetic award', judging_questions=['One?', 'Two?', 'Three?'])
        entry = Nomination.objects.create(edition=edition, category=category, nominee_name='PRIVATE SYNTHETIC NOMINEE', nominee_email='private@example.invalid', nominator_name='PRIVATE CONTACT', nominator_email='contact@example.invalid', fingerprint='synthetic-unique', token_expires_at=timezone.now(), status='finalist')
        NomineeResponse.objects.create(nomination=entry, completed_at=timezone.now(), publication_consent=consent)
        result = Result.objects.create(edition=edition, category=category, nomination=entry, name='Approved synthetic public profile', kind='finalist', approved=approved)
        return edition, entry, result

    def test_limited_editor_results_do_not_reveal_private_records(self):
        edition, entry, result = self.result_fixture()
        self.grant('change_result')
        response = self.client.get('/editor/results/')
        self.assertNotContains(response, result.name)
        self.assertNotContains(response, entry.nominee_name)
        self.assertEqual(self.client.get(f'/editor/results/{result.pk}/').status_code, 404)
        from awards.models import NomineeResponse
        NomineeResponse.objects.filter(nomination=entry).update(publication_consent=True)
        result.approved = True
        result.save()
        edition.results_stage = 'finalists'
        edition.save()
        url = f'/editor/results/{result.pk}/'
        response = self.client.get(url)
        self.assertContains(response, result.name)
        self.assertNotContains(response, 'name="nomination"')
        self.assertNotContains(response, entry.nominee_name)
        response = self.client.post(url, {'name': 'Updated public profile', 'summary': 'Synthetic approved story', 'approved': '', 'nomination': 99999, 'kind': 'winner'})
        self.assertEqual(response.status_code, 302)
        result.refresh_from_db()
        self.assertEqual(result.name, 'Updated public profile')
        self.assertTrue(result.approved)
        self.assertEqual(result.kind, 'finalist')
        NomineeResponse.objects.filter(nomination=entry).update(publication_consent=False)
        self.assertEqual(self.client.post(url, {'name': 'Disallowed', 'summary': ''}).status_code, 404)
        result.refresh_from_db()
        self.assertEqual(result.name, 'Updated public profile')

    def test_full_admin_publication_and_edition_word_limits(self):
        edition, entry, result = self.result_fixture()
        self.user.is_superuser = True
        self.user.save()
        self.client.force_login(self.user)
        url = f'/editor/results/{result.pk}/'
        response = self.client.get(url)
        self.assertContains(response, 'Approve for public use')
        payload = {field.name: field.value() if field.value() is not None else '' for field in response.context['form']}
        payload.update(approved='on')
        response = self.client.post(url, payload)
        self.assertContains(response, 'publication consent')
        result.refresh_from_db()
        self.assertFalse(result.approved)
        response = self.client.get(f'/editor/editions/{edition.pk}/')
        self.assertContains(response, 'Nomination: what changed')
        self.assertNotContains(response, 'name="nomination_word_limits"')
        self.assertNotContains(response, 'name="retention_policy_confirmed"')
        self.assertNotContains(response, 'name="nominations_open"')
        payload = {field.name: field.value() if field.value() is not None else '' for field in response.context['form']}
        payload.update(nomination_limit_what_changed=111, results_stage='finalists')
        self.assertEqual(self.client.post(f'/editor/editions/{edition.pk}/', payload).status_code, 302)
        edition.refresh_from_db()
        self.assertEqual(edition.nomination_word_limits['what_changed'], 111)

    def test_editor_signin_help_throttle_and_post_only_logout(self):
        from django.test import Client
        response = self.client.get('/editor/login/?next=https://evil.example/')
        self.assertContains(response, 'Sign in to the website editor')
        self.assertNotContains(response, '/staff/')
        self.grant('change_sitecontent')
        self.assertContains(self.client.get('/editor/help/'), 'public demo')
        self.assertEqual(self.client.get('/editor/logout/').status_code, 405)
        self.assertEqual(self.client.post('/editor/logout/').status_code, 302)
        self.assertEqual(self.client.get('/editor/').status_code, 302)
        client = Client()
        codes = [client.post('/editor/login/', {'username': '', 'password': ''}).status_code for _ in range(11)]
        self.assertEqual(codes[-1], 429)
        self.assertEqual(client.post('/staff/login/', {}).status_code, 429)
        self.assertIn('no-store', client.get('/editor/login/')['Cache-Control'])

    def test_add_requires_separate_permission_and_safe_model_allowlist(self):
        from awards.models import Edition, Supporter
        edition = Edition.objects.create(slug='synthetic', label='Synthetic year')
        self.grant('change_supporter')
        self.assertEqual(self.client.get('/editor/supporters/new/').status_code, 403)
        self.user.user_permissions.add(Permission.objects.get(codename='add_supporter', content_type__app_label='awards'))
        response = self.client.get('/editor/supporters/new/')
        self.assertContains(response, 'Add supporter')
        self.assertEqual(Supporter.objects.count(), 0)
        self.assertEqual(self.client.post('/editor/supporters/new/', {'edition': edition.pk, 'name': 'New synthetic supporter', 'link': ''}).status_code, 302)
        self.assertEqual(Supporter.objects.get().name, 'New synthetic supporter')
        self.assertEqual(self.client.get('/editor/results/new/').status_code, 403)

    def test_forms_are_grouped_with_named_sections(self):
        self.grant('change_sitecontent')
        response = self.client.get('/editor/wording/1/')
        self.assertContains(response, '<legend>Home &amp; About</legend>', html=True)
        self.assertContains(response, '<legend>Award story</legend>', html=True)
        self.assertContains(response, 'Jump to a part of this form')
        self.assertContains(response, 'Home page heading')
        self.assertNotContains(response, 'Hero title:')

    def test_limited_public_story_is_bounded_and_judge_cannot_write(self):
        edition, entry, result = self.result_fixture(approved=True, consent=True, stage='finalists')
        self.grant('change_result')
        response = self.client.post(f'/editor/results/{result.pk}/', {'name': result.name, 'summary': 'x' * 4001})
        self.assertContains(response, '4000 characters')
        result.refresh_from_db()
        self.assertEqual(result.summary, '')
        self.user.user_permissions.clear()
        self.assertEqual(self.client.post('/editor/wording/1/', {'hero_title': 'Not allowed'}).status_code, 403)
        self.site.refresh_from_db()
        self.assertNotEqual(self.site.hero_title, 'Not allowed')
        self.user.is_active = False
        self.user.save()
        self.assertEqual(self.client.get('/editor/').status_code, 302)


    def test_partner_safe_image_and_optional_link(self):
        import io, tempfile
        from pathlib import Path
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings
        from awards.models import Edition, Supporter
        edition = Edition.objects.create(slug='synthetic', label='Synthetic year')
        partner = Supporter.objects.create(edition=edition, name='Synthetic supporter')
        self.grant('change_supporter')
        url = f'/editor/supporters/{partner.pk}/'
        self.assertContains(self.client.get(url), 'PNG or JPEG')
        self.assertContains(self.client.post(url, {'edition': edition.pk, 'name': 'Synthetic supporter', 'link': 'javascript:alert(1)'}), 'Enter a valid URL')
        with tempfile.TemporaryDirectory(prefix='editor-test-', dir=__import__('os').environ.get('TMPDIR')) as media, override_settings(MEDIA_ROOT=media):
            image = io.BytesIO()
            Image.new('RGB', (3, 3), '#123456').save(image, format='PNG')
            raw = image.getvalue() + b'PRIVATE-TRAILER'
            response = self.client.post(url, {'edition': edition.pk, 'name': 'Synthetic supporter', 'link': '', 'logo': SimpleUploadedFile('../../safe.png', raw, 'image/png')})
            self.assertEqual(response.status_code, 302)
            partner.refresh_from_db()
            self.assertTrue(Path(partner.logo.path).resolve().is_relative_to(Path(media).resolve()))
            self.assertNotIn(b'PRIVATE-TRAILER', Path(partner.logo.path).read_bytes())
            self.assertNotContains(self.client.get(url), '/not-public/')
            self.assertContains(self.client.get(url), 'An image is saved')
            response = self.client.get(partner.logo_url)
            self.assertEqual(response.status_code, 200)
            b''.join(response.streaming_content)
            self.assertEqual(self.client.get('/not-public/' + partner.logo.name).status_code, 404)



