"""Explicit public-content fields; no arbitrary model or field selection."""
from django import forms
from . import models
from .admin import SiteContentEditor


class PublicImageInput(forms.ClearableFileInput):
    def render(self, name, value, attrs=None, renderer=None):
        from django.template.loader import render_to_string
        from django.utils.safestring import mark_safe
        return mark_safe(render_to_string('editor/image_input.html', self.get_context(name, value, attrs)))


WORDING_FIELDS = [
    'brand_name', 'hero_title', 'hero_intro', 'about_intro',
    'award_story_eyebrow', 'award_story_heading', 'award_story_intro',
    'story_stone_eyebrow', 'story_stone_heading', 'story_stone_copy',
    'keystone_eyebrow', 'keystone_heading', 'keystone_copy',
    'award_concept_note', 'maker_ethics_copy',
]

class WordingForm(SiteContentEditor):
    class Meta:
        model = models.SiteContent
        fields = WORDING_FIELDS
        labels = {'brand_name': 'Website name', 'hero_title': 'Home page heading', 'hero_intro': 'Home page introduction', 'about_intro': 'About page introduction', 'award_story_eyebrow': 'Small label above the award story', 'story_stone_eyebrow': 'Small label above the Story Stone', 'keystone_eyebrow': 'Small label above the Keystone', 'maker_ethics_copy': 'Materials and makers: public wording'}
        widgets = {name: forms.Textarea(attrs={'rows': 4}) for name in ['hero_intro', 'about_intro', 'award_story_intro', 'story_stone_copy', 'keystone_copy', 'award_concept_note', 'maker_ethics_copy']}


class EventForm(forms.ModelForm):
    class Meta:
        model = models.Event
        fields = ['edition', 'kind', 'title', 'event_date', 'venue', 'dress_code', 'access_details', 'price_label', 'ticket_provider', 'provider_event_id', 'ticket_sales_open']
        labels = {'kind': 'Which event?', 'event_date': 'Date and time (UK time)', 'provider_event_id': 'Ticket provider event ID', 'ticket_sales_open': 'Show ticket booking on the public page'}
        help_texts = {'event_date': 'Leave blank until confirmed. Example: 25/06/2027 18:30.', 'provider_event_id': 'Only the event ID. Never paste an embed code or HTML.', 'ticket_sales_open': 'Enable only when the provider event and prices are approved. This does not create a provider account.'}
        widgets = {'event_date': forms.DateTimeInput(format='%d/%m/%Y %H:%M', attrs={'placeholder': 'DD/MM/YYYY HH:MM'})}


class ProgrammeForm(forms.ModelForm):
    class Meta:
        model = models.ProgrammeItem
        fields = ['event', 'time_label', 'title', 'description', 'position']
        labels = {'position': 'Order on the page', 'time_label': 'Time or timing note'}


class AwardForm(forms.ModelForm):
    question_1 = forms.CharField(label='Judging question 1', widget=forms.Textarea(attrs={'rows': 3}))
    question_2 = forms.CharField(label='Judging question 2', widget=forms.Textarea(attrs={'rows': 3}))
    question_3 = forms.CharField(label='Judging question 3', widget=forms.Textarea(attrs={'rows': 3}))
    question_limit_1 = forms.IntegerField(label='Question 1 answer word limit', min_value=1, max_value=1000)
    question_limit_2 = forms.IntegerField(label='Question 2 answer word limit', min_value=1, max_value=1000)
    question_limit_3 = forms.IntegerField(label='Question 3 answer word limit', min_value=1, max_value=1000)
    tags = forms.MultipleChoiceField(label='Who can enter?', required=False, choices=[('people', 'People'), ('young', 'Young people'), ('organisations', 'Organisations'), ('partnerships', 'Partnerships')], widget=forms.CheckboxSelectMultiple)
    class Meta:
        model = models.Category
        fields = ['edition', 'name', 'position', 'audience', 'summary', 'description', 'object_type', 'special_requirement', 'tags']
        labels = {'position': 'Order on the page', 'object_type': 'Award object', 'special_requirement': 'Additional eligibility requirement'}
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for i in range(1, 4):
            self.fields[f'question_{i}'].initial = (self.instance.judging_questions or ['', '', ''])[i-1]
            self.fields[f'question_limit_{i}'].initial = (self.instance.question_word_limits or [200]*3)[i-1]
    def clean(self):
        data = super().clean()
        # An invalid individual question already has its own field error. Do not
        # replace a valid stored JSON list with blanks and provoke an error on
        # a deliberately hidden model field during ModelForm._post_clean.
        if all(f'question_{i}' in data for i in range(1, 4)):
            self.instance.judging_questions = [data[f'question_{i}'] for i in range(1, 4)]
        if all(f'question_limit_{i}' in data for i in range(1, 4)):
            self.instance.question_word_limits = [data[f'question_limit_{i}'] for i in range(1, 4)]
        return data


class ContactForm(forms.ModelForm):
    welcome_lines = forms.CharField(label='Welcomes in different languages', required=False, widget=forms.Textarea(attrs={'rows': 5}), help_text='One per line: language | welcome. For example: Gaelic | Fàilte. Leave blank to remove the list.')
    class Meta:
        model = models.SiteContent
        fields = ['welcome_note', 'contact_email', 'phone', 'charity_number', 'postal_address', 'charity_website_url', 'youtube_url', 'facebook_url', 'linkedin_url', 'x_url', 'instagram_url']
        labels = {'contact_email': 'Public enquiry email', 'phone': 'Public phone number', 'welcome_note': 'Edward’s approved welcome note'}
        help_texts = {'phone': 'Use the approved full number. A valid UK or international number becomes a click-to-call link; masked or incomplete numbers are shown as text only.', 'postal_address': 'The charity’s public postal address in the footer. Do not enter a private home address.', 'welcome_note': 'Leave blank until approved; the public page will explain that Edward’s welcome is still to come.'}
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['welcome_lines'].initial = '\n'.join(' | '.join(pair) for pair in self.instance.welcome_languages)
        from django.core.validators import URLValidator
        for name in ['charity_website_url', 'youtube_url', 'facebook_url', 'linkedin_url', 'x_url', 'instagram_url']:
            self.fields[name].validators.append(URLValidator(schemes=['http', 'https']))
            self.fields[name].help_text = 'Full approved HTTP or HTTPS website address. Leave blank to hide this link. The same social links appear in About and every public footer.'
    def clean(self):
        data = super().clean()
        pairs = []
        for line in data.get('welcome_lines', '').splitlines():
            if not line.strip():
                continue
            parts = [part.strip() for part in line.split('|')]
            if len(parts) != 2 or not all(parts):
                self.add_error('welcome_lines', 'Use language | welcome, with one welcome per line.')
                break
            pairs.append(parts)
        self.instance.welcome_languages = pairs
        return data


ARTWORK_PREFIXES = ['bridge_scene', 'story_stone', 'story_stone_front', 'keystone', 'keystone_front']


class ArtworkForm(SiteContentEditor):
    class Meta:
        model = models.SiteContent
        fields = [prefix + suffix for prefix in ARTWORK_PREFIXES for suffix in ['_image', '_image_alt', '_caption']]
        widgets = {prefix + '_image': PublicImageInput for prefix in ARTWORK_PREFIXES}
        help_texts = {prefix + '_image': 'Public artwork only. PNG or JPEG, up to 5 MiB and 25 million pixels. SVG is not accepted. Images are re-encoded to remove metadata. Clear the image and save to restore the supplied concept artwork.' for prefix in ARTWORK_PREFIXES}
        help_texts.update({prefix + '_caption': 'Short visible description below this image. The separate Design concept label stays in place; Story Stone images also retain the example-wording notice. Do not imply these are photographs of finished awards.' for prefix in ARTWORK_PREFIXES})
        labels = {'bridge_scene_image': 'Full award set image', 'bridge_scene_image_alt': 'Full award set alternative text', 'story_stone_image': 'Story Stone three-quarter view', 'story_stone_image_alt': 'Story Stone three-quarter view alternative text', 'keystone_image': 'Keystone three-quarter view', 'keystone_image_alt': 'Keystone three-quarter view alternative text'}


from .admin import LogoEditor

class SupporterForm(LogoEditor):
    class Meta:
        model = models.Supporter
        fields = ['edition', 'name', 'logo', 'link']
        labels = {'link': 'Website link (optional)'}
        widgets = {'logo': PublicImageInput}
        help_texts = {'logo': 'Public logo only: PNG or JPEG, up to 5 MiB and 25 million pixels. SVG is not accepted. Images are checked and re-encoded; do not upload private evidence here.'}


class PartnerForm(LogoEditor):
    """Offer real, unoccupied places; model and SQL rules remain authoritative."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from django.urls import reverse
        default_edition = models.Edition.objects.filter(is_current=True).first()
        if not self.instance.pk and self.initial.get('edition') is None:
            self.initial['edition'] = default_edition.pk if default_edition else ''
        values = self.data if self.is_bound else self.initial
        edition_id = str(values.get('edition', '') or '')
        selected_slot = values.get('slot_type', '')
        self.partner_choices = {}
        others = models.Sponsor.objects.exclude(pk=self.instance.pk).select_related('category', 'edition')
        for edition in models.Edition.objects.all():
            occupied = list(others.filter(edition=edition))
            headline = next((p for p in occupied if p.slot_type == 'headline'), None)
            taken = {p.category_id for p in occupied if p.slot_type == 'category'}
            awards = list(models.Category.objects.filter(edition=edition, object_type='stone').order_by('position', 'pk')[:9])
            available = [c for c in awards if c.pk not in taken]
            self.partner_choices[str(edition.pk)] = {
                'slots': [{'value': 'headline', 'label': 'Headline'}] if not headline else [],
                'awards': [{'value': str(c.pk), 'label': c.name} for c in available],
                'occupied': [{'label': f'{p.get_slot_type_display()}: {p.category.name if p.category_id else "Both days and Lifetime Keystone"} — {p.name}', 'url': reverse('editor_edit', kwargs={'section': 'partners', 'pk': p.pk})} for p in occupied if p.slot_type in {'headline', 'category'}],
            }
            if available:
                self.partner_choices[str(edition.pk)]['slots'].append({'value': 'category', 'label': 'Category'})
        selected = self.partner_choices.get(edition_id, {'slots': [], 'awards': [], 'occupied': []})
        self.fields['slot_type'].choices = [('', 'Choose a placement')] + [(s['value'], s['label']) for s in selected['slots']]
        self.fields['slot_type'].error_messages['invalid_choice'] = 'This placement is not available in this edition. Edit the existing partner below, or choose another available placement.'
        self.fields['category'].queryset = models.Category.objects.filter(pk__in=[c['value'] for c in selected['awards']]).order_by('position', 'pk')
        self.fields['category'].empty_label = 'Choose the award this partner supports'
        self.fields['category'].error_messages['invalid_choice'] = 'Choose an available Story Stone award in this edition. Edit the existing partner below if its place is already taken.'
        self.category_visible = selected_slot == 'category'
        self.occupied_partners = selected['occupied']

    def _update_errors(self, errors):
        # A place may be taken after the choices were built. Keep validation,
        # translate only our two known uniqueness constraints, not other errors.
        from django.core.exceptions import ValidationError
        if hasattr(errors, 'error_dict'):
            mapped = {}
            for field, messages in errors.error_dict.items():
                mapped[field] = [ValidationError('This partner place has just been assigned. Edit the existing partner from the Partners list, or choose another available place.') if any(name in str(error) for name in ('one_named_sponsor_slot', 'one_sponsor_per_category')) else error for error in messages]
            errors = ValidationError(mapped)
        super()._update_errors(errors)

    class Meta:
        model = models.Sponsor
        fields = ['edition', 'slot_type', 'category', 'name', 'logo', 'link']
        labels = {'slot_type': 'Partner placement', 'category': 'Award supported', 'link': 'Website link (optional)'}
        widgets = {'logo': PublicImageInput}
        help_texts = dict(SupporterForm.Meta.help_texts, slot_type='Headline covers both days and the Lifetime Keystone. Category supports one of the nine Story Stone awards. Each place has one partner.', category='Only available Story Stone awards for this edition appear, in award order. Lifetime Keystone is covered by Headline.')


class MakerForm(forms.ModelForm):
    class Meta:
        model = models.MakerCredit
        fields = ['edition', 'name', 'description', 'link', 'approved']
        labels = {'approved': 'Approved to appear on the public website', 'link': 'Website link (optional)'}


class EditionForm(forms.ModelForm):
    class Meta:
        model = models.Edition
        fields = ['label', 'year', 'nomination_deadline', 'response_deadline', 'results_stage']
        labels = {'label': 'Edition name', 'results_stage': 'Results to show publicly', 'nomination_deadline': 'Nominations close (UK time)', 'response_deadline': 'Nominee responses close (UK time)'}
        help_texts = {'results_stage': 'Only approved, completed, consenting profiles can appear. Saving this does not approve profiles or send announcements.', 'nomination_deadline': 'Leave blank until agreed. Opening intake is a separate organiser task.', 'response_deadline': 'Leave blank until agreed.'}
        widgets = {name: forms.DateTimeInput(format='%d/%m/%Y %H:%M', attrs={'placeholder': 'DD/MM/YYYY HH:MM'}) for name in ['nomination_deadline', 'response_deadline']}
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        labels = {'what_changed': 'what changed', 'who_benefited': 'who benefited', 'how_known': 'how do you know', 'will_last': 'will it last', 'beneficiary_quote': 'beneficiary quote'}
        for prefix, stored in [('nomination', self.instance.nomination_word_limits), ('response', self.instance.response_word_limits)]:
            for key, value in stored.items():
                self.fields[f'{prefix}_limit_{key}'] = forms.IntegerField(label=f'{prefix.title()}: {labels[key]} — word limit', min_value=1, max_value=1000, initial=value, help_text='Maximum words for this answer. Existing invitations keep their recorded category questions and limits.')
    def clean(self):
        data = super().clean()
        for prefix, field in [('nomination', 'nomination_word_limits'), ('response', 'response_word_limits')]:
            stored = getattr(self.instance, field)
            setattr(self.instance, field, {key: data.get(f'{prefix}_limit_{key}', value) for key, value in stored.items()})
        return data


class PublicResultForm(forms.ModelForm):
    summary = forms.CharField(label='Public story', required=False, max_length=4000, widget=forms.Textarea(attrs={'rows': 5}), help_text='Public, permission-cleared wording only. Maximum 4,000 characters.')
    class Meta:
        model = models.Result
        fields = ['name', 'summary']
        labels = {'name': 'Approved public display name', 'summary': 'Public story'}
    def _update_errors(self, errors):
        # Private-model validation may mention a relation deliberately not exposed.
        # Keep its explanation as a form error, never add a private choice field.
        from django.core.exceptions import ValidationError, NON_FIELD_ERRORS
        if hasattr(errors, 'error_dict'):
            errors = ValidationError({key if key in self.fields else NON_FIELD_ERRORS: value for key, value in errors.error_dict.items()})
        super()._update_errors(errors)


class ResultApprovalForm(PublicResultForm):
    class Meta:
        model = models.Result
        fields = ['name', 'summary', 'quote', 'approved']
        labels = {'name': 'Approved public display name', 'summary': 'Public story', 'quote': 'Permission-cleared beneficiary quote', 'approved': 'Approve for public use'}
        help_texts = {'approved': 'Requires a complete response, eligible status and separate publication consent. The year’s public result stage is a separate control.', 'quote': 'Only the exact quote for which the nominee gave permission may be used.'}


FORMS = {'wording': WordingForm, 'events': EventForm, 'programme': ProgrammeForm, 'awards': AwardForm, 'contact': ContactForm, 'artwork': ArtworkForm, 'partners': PartnerForm, 'supporters': SupporterForm, 'makers': MakerForm, 'editions': EditionForm, 'results': PublicResultForm}
