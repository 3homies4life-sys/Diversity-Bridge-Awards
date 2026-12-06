from pathlib import Path
from django.conf import settings
from django.core.management import call_command
from django.test import TestCase, override_settings


@override_settings(DEBUG=True)
class EmailPublicUpdateTests(TestCase):
    def setUp(self):
        call_command('seed_content', verbosity=0)

    def test_partner_layout_has_only_headline_and_nine_ordered_square_slots(self):
        response = self.client.get('/partner/')
        self.assertContains(response, 'data-sponsor-slot=', count=10)
        self.assertNotContains(response, 'data-sponsor-slot="festival"')
        self.assertContains(response, 'partner-square', count=9)
        self.assertContains(response, 'A table of ten')
        self.assertContains(response, 'Five seats')
        self.assertContains(response, 'Request the partnership pack')
        self.assertNotContains(response, '£10,000')
        self.assertNotContains(response, '£2,500')
        from awards.models import Edition, Sponsor
        sponsor = Sponsor.objects.create(edition=Edition.objects.get(is_current=True), slot_type='headline', name='Synthetic test partner')
        self.assertContains(self.client.get('/festival/'), 'Synthetic test partner')

    def test_awards_use_supplied_concepts_and_editable_replacement_copy(self):
        response = self.client.get('/awards/')
        for text in ['Made from the Granite City', 'awards-set-1600.jpg', 'story-stone-800.webp',
                     'keystone-800.webp', 'Design concept', 'the wording shown is an example',
                     'granite-effect', 'polished brass', 'navy base']:
            with self.subTest(text=text):
                self.assertContains(response, text)
        self.assertNotContains(response, 'Scottish oak')
        self.assertNotContains(response, 'award-bridge.svg')
        from awards.models import SiteContent
        site = SiteContent.objects.get()
        site.story_stone_copy = 'Staff approved stone description'
        site.save()
        call_command('seed_content', verbosity=0)
        self.assertContains(self.client.get('/awards/'), 'Staff approved stone description')

    def test_festival_and_ticket_facts_follow_confirmed_brief_with_dynamic_dates(self):
        response = self.client.get('/festival/')
        for text in ['African, Asian, Scottish and Eastern European', '250', 'Provisional',
                     'community performances (unpaid)', 'Luma', 'Tickets coming soon', 'Aberdeen']:
            with self.subTest(text=text):
                self.assertContains(response, text)
        self.assertNotContains(response, 'provider details are confirmed')
        self.assertNotContains(response, '<iframe')
        awards = self.client.get('/awards/')
        self.assertContains(awards, '220')
        from awards.models import Event
        from django.utils import timezone
        from datetime import datetime
        event = Event.objects.get(kind='festival')
        event.event_date = timezone.make_aware(datetime(2031, 4, 9, 12, 0))
        event.venue = 'Staff approved venue'
        event.save()
        response = self.client.get('/festival/')
        self.assertContains(response, '9 April 2031')
        self.assertContains(response, 'Staff approved venue')

    def test_accessible_social_icons_and_visible_pausable_welcome_are_available(self):
        response = self.client.get('/')
        self.assertContains(response, 'class="welcome-pause"')
        self.assertContains(response, 'type="button" aria-controls="community-welcomes" hidden>Pause welcomes</button>')
        self.assertNotContains(response, 'Animate welcomes')
        self.assertContains(response, 'class="welcome-track"')
        self.assertContains(response, 'id="welcome-motion-help"')
        self.assertContains(response, 'press Space to pause or resume')
        for platform in ['youtube', 'facebook', 'linkedin', 'x', 'instagram']:
            self.assertContains(response, f'/static/img/social/{platform}.svg')
        script = (settings.BASE_DIR / 'static/js/brand.js').read_text(encoding='utf-8')
        self.assertIn('setCustomValidity', script)
        self.assertNotIn('Animate welcomes', script)
        self.assertIn('event.code !== "Space"', script)
        self.assertIn('mouseenter', script)
        self.assertIn('prefers-reduced-motion', script)

    def test_public_page_titles_keep_full_awards_name(self):
        for route in ['/', '/festival/', '/awards/', '/partner/', '/about/', '/privacy/', '/results/']:
            with self.subTest(route=route):
                response = self.client.get(route)
                self.assertRegex(response.content.decode(), r'<title>[^<]*The Diversity Bridge Awards[^<]*</title>')

    def test_footer_keeps_privacy_editor_navigation_and_complete_markup(self):
        from django.urls import reverse
        for route in ['/', '/about/', '/awards/']:
            response = self.client.get(route)
            self.assertNotContains(response, '[truncated]')
            self.assertContains(response, f'href="{reverse("editor_home")}"')
            self.assertContains(response, 'href="/privacy/"')
            self.assertContains(response, 'tel:+447719326053')
            self.assertContains(response, '</footer>')

    def test_awards_prices_are_editable_without_stale_hardcoded_amounts(self):
        from awards.models import Event
        event = Event.objects.get(kind='awards')
        event.price_label = 'Staff-approved public ticket price'
        event.save()
        response = self.client.get('/awards/')
        self.assertContains(response, event.price_label)
        self.assertNotContains(response, '£60')
        self.assertNotContains(response, '£75')

    def test_front_views_have_accessible_concept_disclosures(self):
        response = self.client.get('/awards/')
        self.assertContains(response, 'story-stone-front-800.webp')
        self.assertContains(response, 'keystone-front-800.webp')
        self.assertContains(response, 'View front design concept', count=2)

    def test_supplied_identity_and_footer_are_rendered(self):
        response = self.client.get('/')
        for text in ['The Diversity Bridge Awards', 'logo-horizontal-for-light-backgrounds.svg',
                     'logo-horizontal-for-dark-backgrounds.svg', 'favicon.ico', 'apple-touch-icon-180.png',
                     'property="og:image"', '07719 326 053', 'SC053270', 'Balmoral Hub',
                     'https://www.youtube.com/@DiversityBridgeSCIO',
                     'https://www.facebook.com/profile.php?id=61557907528451',
                     'https://www.linkedin.com/company/diversity-bridge-scotland/',
                     'https://x.com/DiverbridgeSCIO', 'https://www.instagram.com/diversitybridgescio/']:
            with self.subTest(text=text):
                self.assertContains(response, text)
        from awards.models import SiteContent
        site = SiteContent.objects.get()
        site.hero_title = 'A staff-edited headline'
        site.save()
        call_command('seed_content', verbosity=0)
        self.assertContains(self.client.get('/'), 'A staff-edited headline')
