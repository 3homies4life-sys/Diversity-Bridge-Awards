"""Focused catalogue presentation and editor-data preservation contracts."""
from pathlib import Path
from django.conf import settings
from django.core.management import call_command
from django.test import TestCase, override_settings


@override_settings(DEBUG=True)
class AwardCardRefinementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('seed_content', verbosity=0)

    def test_comparison_grid_has_scoped_responsive_content_driven_styles(self):
        response = self.client.get('/awards/')
        self.assertContains(response, '/static/css/award-cards.css')
        css = (settings.BASE_DIR / 'static/css/award-cards.css').read_text()
        for contract in ['.awards-page .award-catalogue', 'repeat(3, minmax(0, 1fr))',
                         'repeat(2, minmax(0, 1fr))', 'align-items: start',
                         'object-fit: contain', 'overflow-wrap: anywhere']:
            self.assertIn(contract, css)
        self.assertNotIn('grid-auto-rows:', css)
        self.assertNotIn('overflow: hidden', css)

    def test_each_card_reports_real_partner_or_honest_availability(self):
        self.assertContains(self.client.get('/awards/'), 'Partner: available', count=10)
        from awards.models import Category, Sponsor
        category = Category.objects.order_by('position').first()
        Sponsor.objects.create(edition=category.edition, category=category, slot_type='category',
                               name='Synthetic Community Partner', link='https://example.invalid/partner')
        response = self.client.get('/awards/')
        self.assertContains(response, 'Partner: available', count=9)
        self.assertContains(response, 'Synthetic Community Partner')
        self.assertContains(response, 'https://example.invalid/partner')

    def test_all_ten_categories_keep_editable_copy_questions_and_nomination_destinations(self):
        from awards.models import Category
        from django.utils.html import escape
        categories = list(Category.objects.order_by('position'))
        self.assertEqual(len(categories), 10)
        response = self.client.get('/awards/')
        self.assertContains(response, '<details><summary>Read the criteria</summary>', count=10)
        self.assertContains(response, 'Judges look for', count=10)
        self.assertContains(response, 'A Story Stone', count=9)
        self.assertContains(response, '<strong>The Keystone</strong>', count=1)
        self.assertContains(response, 'id="category-empty" hidden')
        for category in categories:
            for text in [category.name, category.summary, category.description, category.audience, *category.judging_questions]:
                self.assertContains(response, escape(text))
            self.assertContains(response, '/nominate/?category=' + category.slug)
        category = categories[0]
        category.name = 'Synthetic edited category title'
        category.judging_questions[0] = 'Synthetic edited judging question?'
        category.save()
        response = self.client.get('/awards/')
        self.assertContains(response, category.name)
        self.assertContains(response, category.judging_questions[0])

    def test_keystone_uses_headline_partner_not_a_story_stone_slot(self):
        from awards.models import Edition, Sponsor
        Sponsor.objects.create(edition=Edition.objects.get(is_current=True), slot_type='headline', name='Synthetic Headline Partner')
        response = self.client.get('/awards/')
        catalogue = response.content.decode().split('<div class="award-catalogue">', 1)[1].split('<section class="object-section"', 1)[0]
        self.assertEqual(catalogue.count('Synthetic Headline Partner'), 1)
        self.assertContains(response, 'Presented by', count=1)
        self.assertContains(response, 'Partner: available', count=9)
