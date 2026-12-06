"""Disconnect booking, never delete the two structural event pages."""
import re
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client, TestCase
from awards.models import Edition, Event, ProgrammeItem, SiteContent


class EventDisconnectTests(TestCase):
    def setUp(self):
        SiteContent.objects.create()
        self.edition = Edition.objects.create(slug='synthetic', label='Synthetic year', is_current=True)
        self.event = Event.objects.create(edition=self.edition, kind='festival', title='Synthetic festival',
            ticket_provider='luma', provider_event_id='evt-synthetic-only', ticket_sales_open=True)
        self.other = Event.objects.create(edition=self.edition, kind='awards', title='Synthetic awards',
            ticket_provider='eventbrite', provider_event_id='123456', ticket_sales_open=True)
        ProgrammeItem.objects.create(event=self.event, time_label='Later', title='Synthetic programme')
        self.user = get_user_model().objects.create_user('synthetic-event-editor', is_staff=True)
        self.user.user_permissions.add(Permission.objects.get(codename='change_event', content_type__app_label='awards'))
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.user)
        self.url = f'/editor/events/{self.event.pk}/disconnect-booking/'

    def token(self, response):
        return re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', response.content.decode()).group(1)

    def test_saved_event_offers_safe_confirmation_and_cancel(self):
        edit = f'/editor/events/{self.event.pk}/'
        self.assertContains(self.client.get(edit), 'Disconnect ticket booking')
        response = self.client.get(self.url)
        self.assertContains(response, 'Disconnect ticket booking?')
        self.assertContains(response, 'Synthetic festival')
        self.assertContains(response, 'Synthetic year')
        self.assertContains(response, 'Tickets coming soon')
        self.assertContains(response, 'does not delete')
        self.assertContains(response, 'guest list')
        self.assertContains(response, f'href="{edit}">Cancel</a>')
        self.assertIn('no-store', response['Cache-Control'])
        self.assertIn('noindex', response['X-Robots-Tag'])
        self.assertEqual(self.client.head(self.url).status_code, 200)
        self.client.get(edit)  # Following Cancel is a safe GET, not a save.
        self.event.refresh_from_db()
        self.assertTrue(self.event.ticket_sales_open)
        self.assertEqual(self.event.provider_event_id, 'evt-synthetic-only')

    def test_confirmed_disconnect_clears_only_target_booking_and_public_fallback(self):
        before = Event.objects.filter(pk=self.event.pk).values().get()
        other_before = Event.objects.filter(pk=self.other.pk).values().get()
        edition_before = Edition.objects.filter(pk=self.edition.pk).values().get()
        programme_before = list(ProgrammeItem.objects.values())
        self.assertContains(self.client.get('/festival/'), self.event.ticket_embed_url)
        response = self.client.get(self.url)
        result = self.client.post(self.url, {'csrfmiddlewaretoken': self.token(response), 'confirm': 'disconnect',
            'title': 'Injected title', 'edition': 99999, 'pk': self.other.pk, 'next': 'https://evil.example/'}, HTTP_ORIGIN='http://testserver')
        self.assertRedirects(result, f'/editor/events/{self.event.pk}/')
        after = Event.objects.filter(pk=self.event.pk).values().get()
        for field in before:
            expected = {'ticket_provider': 'none', 'provider_event_id': '', 'ticket_sales_open': False}.get(field, before[field])
            self.assertEqual(after[field], expected, field)
        self.assertEqual(Event.objects.count(), 2)
        self.assertEqual(Event.objects.filter(pk=self.other.pk).values().get(), other_before)
        self.assertEqual(Edition.objects.filter(pk=self.edition.pk).values().get(), edition_before)
        self.assertEqual(list(ProgrammeItem.objects.values()), programme_before)
        public = self.client.get('/festival/')
        self.assertContains(public, 'Tickets coming soon')
        self.assertContains(public, 'Synthetic programme')
        self.assertNotContains(public, 'evt-synthetic-only')
        self.assertNotContains(public, 'Open external ticket booking')
        self.assertNotContains(public, '<iframe')
        from django.utils.html import escape
        self.assertContains(self.client.get('/awards/'), escape(self.other.ticket_embed_url))
        edit = self.client.get(f'/editor/events/{self.event.pk}/')
        form = edit.context['form']
        self.assertEqual(form['ticket_provider'].value(), 'none')
        self.assertEqual(form['provider_event_id'].value(), '')
        self.assertFalse(form['ticket_sales_open'].value())

    def test_csrf_confirmation_methods_and_repeat_submission(self):
        token = self.token(self.client.get(self.url))
        self.assertEqual(self.client.post(self.url, {'confirm': 'disconnect'}).status_code, 403)
        self.assertEqual(self.client.post(self.url, {'confirm': 'disconnect', 'csrfmiddlewaretoken': token}, HTTP_ORIGIN='null').status_code, 403)
        for confirm in ['', 'delete', 'cancel']:
            response = self.client.post(self.url, {'confirm': confirm, 'csrfmiddlewaretoken': token})
            self.assertEqual(response.status_code, 200)
            self.event.refresh_from_db()
            self.assertTrue(self.event.ticket_sales_open)
        for method in ['put', 'patch', 'delete', 'options']:
            self.assertEqual(getattr(self.client, method)(self.url, HTTP_X_CSRFTOKEN=token).status_code, 405)
        for _ in range(2):
            self.assertEqual(self.client.post(self.url, {'confirm': 'disconnect', 'csrfmiddlewaretoken': token}).status_code, 302)
        self.event.refresh_from_db()
        self.assertEqual(self.event.ticket_embed_url, '')
        self.assertEqual(Event.objects.count(), 2)

    def test_permissions_rechecked_after_confirmation_and_no_private_access(self):
        token = self.token(self.client.get(self.url))
        self.user.user_permissions.clear()
        self.assertEqual(self.client.post(self.url, {'confirm': 'disconnect', 'csrfmiddlewaretoken': token}).status_code, 403)
        self.user.user_permissions.add(Permission.objects.get(codename='change_sitecontent', content_type__app_label='awards'))
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, {'confirm': 'disconnect', 'csrfmiddlewaretoken': token}).status_code, 403)
        self.event.refresh_from_db()
        self.assertTrue(self.event.ticket_sales_open)
        self.user.user_permissions.add(Permission.objects.get(codename='change_event', content_type__app_label='awards'))
        staff = self.client.get('/staff/')
        self.assertEqual(staff.status_code, 302)
        self.assertEqual(staff.url, '/judge/')
        judge = self.client.get('/judge/')
        self.assertEqual(judge.status_code, 200)
        self.assertEqual(list(judge.context['entries']), [])
        self.user.refresh_from_db()
        self.assertFalse(self.user.has_perm('awards.view_nomination'))
        self.assertFalse(self.user.has_perm('awards.change_nomination'))
        self.assertEqual(self.client.get('/editor/events/new/').status_code, 403)
        self.assertEqual(self.client.get('/editor/nomination/1/').status_code, 404)
        self.assertEqual(self.client.get('/editor/events/99999/disconnect-booking/').status_code, 404)
        self.user.is_staff = False
        self.user.save()
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.user.is_staff = True
        self.user.is_active = False
        self.user.save()
        self.assertEqual(self.client.post(self.url, {'confirm': 'disconnect', 'csrfmiddlewaretoken': token}).status_code, 302)
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.event.refresh_from_db()
        self.assertTrue(self.event.ticket_sales_open)

    def test_awards_disconnect_preserves_retention_and_festival(self):
        from awards.models import Outbox
        before = Event.objects.filter(pk=self.event.pk).values().get()
        self.edition.retention_policy_confirmed = True
        self.edition.save()
        edition = Edition.objects.values().get(pk=self.edition.pk)
        url = f'/editor/events/{self.other.pk}/disconnect-booking/'
        token = self.token(self.client.get(url))
        self.assertEqual(self.client.post(url, {'confirm': 'disconnect', 'csrfmiddlewaretoken': token}).status_code, 302)
        self.assertEqual(Event.objects.filter(pk=self.event.pk).values().get(), before)
        self.assertEqual(Edition.objects.values().get(pk=self.edition.pk), edition)
        self.assertContains(self.client.get('/awards/'), 'Tickets coming soon')
        self.assertNotContains(self.client.get('/awards/'), '<iframe')
        self.assertEqual(Outbox.objects.count(), 0)

    def test_atomic_audit_and_no_provider_identifier_in_log(self):
        from unittest.mock import patch
        from django.contrib.admin.models import LogEntry
        token = self.token(self.client.get(self.url))
        with patch('django.contrib.admin.models.LogEntry.objects.create', side_effect=RuntimeError('synthetic audit failure')):
            with self.assertRaises(RuntimeError):
                self.client.post(self.url, {'confirm': 'disconnect', 'csrfmiddlewaretoken': token})
        self.event.refresh_from_db()
        self.assertTrue(self.event.ticket_sales_open)
        self.assertEqual(LogEntry.objects.count(), 0)
        self.client.post(self.url, {'confirm': 'disconnect', 'csrfmiddlewaretoken': token})
        log = LogEntry.objects.get()
        self.assertEqual(log.object_id, str(self.event.pk))
        self.assertNotIn('evt-synthetic-only', log.change_message)
        self.assertIn('Disconnected ticket booking', log.change_message)

