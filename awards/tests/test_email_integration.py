"""End-to-end content invariants after combining the email-update workstreams."""
from django.test import TestCase, override_settings
from django.core.management import call_command
from awards.models import Event, SiteContent, Edition

@override_settings(DEBUG=True)
class CombinedEmailUpdateTests(TestCase):
    def setUp(self):
        call_command('seed_content', verbosity=0)

    def test_phone_link_is_real_and_tracks_staff_edits(self):
        site=SiteContent.objects.get()
        expected='tel:+'+'44'+'7719326053'
        self.assertContains(self.client.get('/'), 'href="'+expected+'"')
        site.phone='01224 555 019';site.save()
        self.assertContains(self.client.get('/'), 'href="tel:+441224555019"')
        self.assertContains(self.client.get('/'), '01224 555 019')
        site.phone='not a number';site.save()
        self.assertNotContains(self.client.get('/'), 'href="tel:not')

    def test_open_luma_booking_has_no_contradictory_closed_message(self):
        event=Event.objects.get(kind='awards')
        event.ticket_provider='luma';event.provider_event_id='evt-synthetic-test';event.ticket_sales_open=True;event.save()
        response=self.client.get('/awards/')
        self.assertContains(response,'https://lu.ma/embed/event/evt-synthetic-test/simple')
        self.assertNotContains(response,'Booking through Luma is not open yet')
        self.assertNotContains(response,'Tickets coming soon')

    def test_privacy_notice_matches_links_only_and_new_retention_policy(self):
        response=self.client.get('/privacy/')
        self.assertContains(response,'six calendar months after Awards Night')
        self.assertContains(response,'no file uploads')
        self.assertNotContains(response,'any enabled private uploads')
        self.assertNotContains(response,'retention period has not yet been agreed')
        edition=Edition.objects.get(is_current=True)
        edition.retention_days=999;edition.save()
        self.assertNotContains(self.client.get('/privacy/'),'999 days')
        self.assertContains(response,'finalists and winners')
        self.assertNotContains(response,'Luma or Eventbrite')

    def test_links_only_instructions_match_the_actual_forms_even_with_legacy_flag(self):
        from awards.models import Category, Outbox
        from awards.forms import NominationForm
        from awards.services import create_nomination
        nomination_page=self.client.get('/nominate/')
        self.assertNotContains(nomination_page,'enabled private files')
        self.assertNotContains(nomination_page,'words per evidence answer')
        edition=Edition.objects.get(is_current=True)
        edition.allow_uploads=True;edition.save()
        data={'nominee_name':'Synthetic instructions nominee','nominee_email':'nominee@example.test','nominator_name':'Synthetic nominator','nominator_email':'nominator@example.test','category':Category.objects.first().pk,'what_changed':'Change','who_benefited':'People','how_known':'Report','consent':True}
        form=NominationForm(data,edition=edition);self.assertTrue(form.is_valid(),form.errors)
        entry,_=create_nomination(form.cleaned_data,edition)
        private_url=Outbox.objects.get(nomination=entry,kind='nominee_invitation').context['private_url']
        response=self.client.get(private_url)
        self.assertEqual(response.status_code,200)
        self.assertNotContains(response,'files combined')
        self.assertNotContains(response,'Enabled evidence files')
        self.assertNotContains(response,'Up to 300 words per answer')
        self.assertContains(response,'Each answer shows its own word limit')
        self.assertContains(response,'up to five evidence links')

    def test_http_nomination_file_is_rejected_without_saving_an_entry(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from awards.models import Category, Nomination, Outbox
        data={'nominee_name':'Synthetic rejected upload','nominee_email':'nominee@example.test','nominator_name':'Synthetic nominator','nominator_email':'nominator@example.test','category':Category.objects.first().pk,'what_changed':'Change','who_benefited':'People','how_known':'Report','consent':'on','photo':SimpleUploadedFile('sample.txt',b'Synthetic rejected file')}
        response=self.client.post('/nominate/',data)
        self.assertEqual(response.status_code,200)
        self.assertEqual(Nomination.objects.count(),0)
        self.assertEqual(Outbox.objects.count(),0)
        self.assertContains(response,'uploads')

    def test_conflict_flag_returns_judge_to_dashboard_after_removing_entry_access(self):
        from django.contrib.auth.models import User
        from awards.models import Category, Nomination, NomineeResponse, JudgeAssignment
        from django.utils import timezone
        edition=Edition.objects.get(is_current=True);category=Category.objects.first()
        entry=Nomination.objects.create(edition=edition,category=category,nominee_name='Synthetic conflict nominee',nominee_email='nominee@example.test',nominator_name='Synthetic nominator',nominator_email='nominator@example.test',fingerprint='synthetic-conflict-redirect',token_expires_at=timezone.now(),status='complete')
        NomineeResponse.objects.create(nomination=entry,completed_at=timezone.now())
        judge=User.objects.create(username='synthetic-redirect-judge')
        JudgeAssignment.objects.create(judge=judge,category=category)
        self.client.force_login(judge)
        response=self.client.post(f'/judge/{entry.pk}/',{'action':'conflict','note':'Synthetic conflict'},follow=True)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.request['PATH_INFO'],'/judge/')
        self.assertNotContains(response,'Synthetic conflict nominee')
        self.assertEqual(self.client.get(f'/judge/{entry.pk}/').status_code,404)

    def test_nomination_confirmation_does_not_claim_captured_email_was_delivered(self):
        # Public confirmation must distinguish a saved/queued invitation from inbox delivery.
        from awards.models import Category
        category=Category.objects.first()
        response=self.client.post('/nominate/',{'nominee_name':'Synthetic integration nominee','nominee_email':'nominee@example.test','nominator_name':'Synthetic nominator','nominator_email':'nominator@example.test','category':category.pk,'what_changed':'A change','who_benefited':'People','how_known':'A report','consent':'on'})
        self.assertEqual(response.status_code,302)
        response=self.client.get(response.url)
        self.assertNotContains(response,'has been emailed')
        self.assertContains(response,'Your nomination is stored')
