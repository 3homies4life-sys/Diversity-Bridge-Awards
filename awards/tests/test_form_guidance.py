from django.test import TestCase, override_settings
from awards.tests import test_workflow as workflow


@override_settings(DEBUG=True)
class FormGuidanceTests(TestCase):
    def setUp(self):
        workflow.NomineeResponseSlice.setUp(self)

    def test_core_guidance_is_exact_accessible_and_private_only(self):
        prompts = {
            'what_changed': 'What changed because of this work?',
            'who_benefited': 'Who benefited, and roughly how many?',
            'how_known': 'How do you know? Numbers, before and after, feedback or reports',
            'will_last': 'Will it last? What keeps the change going?',
        }
        response = self.client.get(self.url)
        form = response.context['form']
        for name, prompt in prompts.items():
            with self.subTest(name=name):
                self.assertEqual(form.fields[name].help_text, prompt)
                self.assertContains(response, f'id="id_{name}_helptext"')
                self.assertContains(response, f'aria-describedby="id_{name}_helptext"')
                self.assertContains(response, prompt)
        self.assertEqual(form.word_limits, {'what_changed': 300, 'who_benefited': 150, 'how_known': 200, 'will_last': 150, 'beneficiary_quote': 20, 'category_0': 200, 'category_1': 200, 'category_2': 200})
        self.assertContains(response, 'Publication permission is optional.')
        self.assertIn('no-store', response['Cache-Control'])
        self.assertEqual(response['Referrer-Policy'], 'same-origin')
        public = self.client.get('/nominate/')
        for name in prompts:
            self.assertFalse(public.context['form'].fields.get(name) and public.context['form'].fields[name].help_text)

    def test_guidance_survives_draft_and_final_validation(self):
        self.assertEqual(self.client.post(self.url, {'action': 'draft', 'what_changed': 'Saved synthetic change'}).status_code, 302)
        self.assertContains(self.client.get(self.url), 'Saved synthetic change')
        invalid = self.client.post(self.url, {'action': 'complete', 'what_changed': 'Retained synthetic change'})
        self.assertContains(invalid, 'This field is required.')
        self.assertContains(invalid, 'Retained synthetic change')
        self.assertContains(invalid, 'Who benefited, and roughly how many?')
        self.entry.refresh_from_db()
        self.assertFalse(self.entry.is_complete)
        self.assertEqual(self.entry.response.answers['what_changed'], 'Saved synthetic change')
        self.assertEqual(self.client.post(self.url, self.complete).status_code, 302)
        self.entry.refresh_from_db()
        self.assertTrue(self.entry.is_complete)
        self.assertFalse(self.entry.response.publication_consent)
        self.assertEqual(self.entry.question_snapshot, ['One?', 'Two?', 'Three?'])

    def test_browser_titles_use_the_full_name(self):
        self.assertContains(self.client.get('/nominate/'), '<title>Nominate | The Diversity Bridge Awards</title>', html=True)
        self.assertContains(self.client.get(self.url), '<title>Private nominee response | The Diversity Bridge Awards</title>', html=True)
