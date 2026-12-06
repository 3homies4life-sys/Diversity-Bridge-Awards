from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from awards.models import Category, Edition
from .utils import TEMPLATE_SETTINGS


@override_settings(TEMPLATES=TEMPLATE_SETTINGS, DEBUG=True)
class CategoryEditorValidationTests(TestCase):
    def setUp(self):
        self.edition = Edition.objects.create(slug="category-validation", label="Synthetic validation")
        user = get_user_model().objects.create_superuser(
            username="synthetic-category-editor", email="category-editor@example.test", password=None
        )
        self.client = Client(enforce_csrf_checks=True, raise_request_exception=False)
        self.client.force_login(user)
        self.url = reverse("admin:awards_category_add")
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.payload = {
            "csrfmiddlewaretoken": self.client.cookies["csrftoken"].value,
            "edition": self.edition.pk,
            "slug": "synthetic-category",
            "position": 1,
            "name": "Synthetic category",
            "tags": ["people"],
            "object_type": "stone",
            "question_1": "One?",
            "question_2": "Two?",
            "question_3": "Three?",
            "question_limit_1": 101,
            "question_limit_2": 102,
            "question_limit_3": 103,
            "_save": "Save",
        }

    def assert_rejected(self, field, value, message):
        response = self.client.post(self.url, {**self.payload, field: value})
        self.assertEqual(response.status_code, 200)
        form = response.context["adminform"].form
        self.assertEqual(form.errors[field], [message])
        self.assertContains(response, message)
        self.assertNotIn("judging_questions", form.fields)
        self.assertNotIn("question_word_limits", form.fields)
        self.assertEqual(Category.objects.count(), 0)
        return form

    def test_add_blank_question_returns_required_error_without_saving(self):
        for index in range(1, 4):
            with self.subTest(index=index):
                self.assert_rejected(f"question_{index}", "", "This field is required.")

    def test_add_whitespace_question_returns_required_error_without_saving(self):
        for index in range(1, 4):
            with self.subTest(index=index):
                form = self.assert_rejected(f"question_{index}", " \t\r\n ", "This field is required.")
                self.assertIn("Enter exactly three non-empty question strings.", form.non_field_errors())

    def test_add_invalid_word_limits_return_field_errors_without_saving(self):
        for value, message in (
            (0, "Ensure this value is greater than or equal to 1."),
            (1001, "Ensure this value is less than or equal to 1000."),
            ("not-a-number", "Enter a whole number."),
        ):
            for index in range(1, 4):
                with self.subTest(value=value, index=index):
                    self.assert_rejected(f"question_limit_{index}", value, message)

    def test_valid_add_persists_three_questions_and_limits(self):
        response = self.client.post(self.url, self.payload)
        self.assertEqual(response.status_code, 302)
        category = Category.objects.get()
        self.assertEqual(category.judging_questions, ["One?", "Two?", "Three?"])
        self.assertEqual(category.question_word_limits, [101, 102, 103])

    def test_invalid_edit_preserves_existing_questions_and_limits(self):
        category = Category.objects.create(
            edition=self.edition, slug=self.payload["slug"], name="Existing category",
            tags=["people"], judging_questions=["Stored one?", "Stored two?", "Stored three?"],
            question_word_limits=[201, 202, 203],
        )
        url = reverse("admin:awards_category_change", args=[category.pk])
        for field, value in (("question_1", ""), ("question_2", "   "),
                             ("question_limit_1", 0), ("question_limit_2", 1001),
                             ("question_limit_3", "not-a-number")):
            with self.subTest(field=field, value=value):
                response = self.client.post(url, {**self.payload, field: value})
                self.assertEqual(response.status_code, 200)
                self.assertIn(field, response.context["adminform"].form.errors)
                category.refresh_from_db()
                self.assertEqual(category.name, "Existing category")
                self.assertEqual(category.judging_questions, ["Stored one?", "Stored two?", "Stored three?"])
                self.assertEqual(category.question_word_limits, [201, 202, 203])
                self.assertEqual(Category.objects.count(), 1)

    def test_model_errors_for_excluded_fields_are_preserved_together(self):
        from django.core.exceptions import NON_FIELD_ERRORS, ValidationError
        from awards.admin import CategoryEditor

        form = CategoryEditor(data=self.payload)
        self.assertTrue(form.is_valid())
        form._update_errors(ValidationError({
            "judging_questions": ["Question validation explanation."],
            "question_word_limits": ["Limit validation explanation."],
            NON_FIELD_ERRORS: ["General validation explanation."],
            "name": ["Name validation explanation."],
        }))
        self.assertEqual(list(form.non_field_errors()), [
            "Question validation explanation.", "Limit validation explanation.",
            "General validation explanation.",
        ])
        self.assertEqual(form.errors["name"], ["Name validation explanation."])

    def test_add_without_csrf_is_rejected(self):
        payload = {key: value for key, value in self.payload.items() if key != "csrfmiddlewaretoken"}
        self.assertEqual(self.client.post(self.url, payload).status_code, 403)
        self.assertEqual(Category.objects.count(), 0)
