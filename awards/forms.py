from django import forms
from django.core.validators import MaxLengthValidator
from .models import Category
class NominationForm(forms.Form):
    nominee_name = forms.CharField(label="Nominee name or organisation", max_length=180)
    nominee_email = forms.EmailField(label="Nominee email")
    nominee_organisation = forms.CharField(label="Nominee organisation (if applicable)",max_length=180,required=False)
    nominator_name = forms.CharField(label="Your name", max_length=180)
    nominator_email = forms.EmailField(label="Your email")
    nominator_relationship = forms.CharField(label="Your relationship to the nominee (optional)",max_length=180,required=False)
    category = forms.ModelChoiceField(queryset=Category.objects.none())
    what_changed = forms.CharField(label="What changed?",widget=forms.Textarea)
    who_benefited = forms.CharField(label="Who benefited?",widget=forms.Textarea)
    how_known = forms.CharField(label="How do you know?",widget=forms.Textarea)

    self_nomination = forms.BooleanField(label="I am nominating myself",required=False)
    name_permission = forms.BooleanField(label="You may tell the nominee my name",required=False)
    consent = forms.BooleanField(label="I agree to the privacy notice and to be contacted about this nomination")
    website = forms.CharField(required=False,widget=forms.HiddenInput)
    def __init__(self,*args,edition=None,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields["category"].queryset = Category.objects.filter(edition=edition)
        from .models import default_nomination_limits
        self.word_limits=edition.nomination_word_limits if edition else default_nomination_limits()
        for name in ("what_changed","who_benefited","how_known"):
            self.fields[name].max_length=10000
            self.fields[name].validators.append(MaxLengthValidator(10000))
            self.fields[name].widget.attrs.update({"rows":4,"data-word-limit":self.word_limits[name],"maxlength":10000})
    def clean(self):
        data=super().clean()
        if self.files:
            self.add_error(None,"No file uploads are accepted. Use evidence links instead.")
        for name,limit in self.word_limits.items():
            if len(data.get(name,"").split())>limit:
                self.add_error(name,f"Use no more than {limit} words.")
        return data
    def clean_website(self):
        if self.cleaned_data.get("website"):
            raise forms.ValidationError("Please leave this field empty.")
        return ""


from django.core.validators import URLValidator,validate_email
from django.core.exceptions import ValidationError
from .services import CORE_ANSWERS

class ResponseForm(forms.Form):
    what_changed = forms.CharField(label="What changed?",help_text="What changed because of this work?",widget=forms.Textarea,required=False)
    who_benefited = forms.CharField(label="Who benefited?",help_text="Who benefited, and roughly how many?",widget=forms.Textarea,required=False)
    how_known = forms.CharField(label="How do you know?",help_text="How do you know? Numbers, before and after, feedback or reports",widget=forms.Textarea,required=False)
    will_last = forms.CharField(label="Will it last?",help_text="Will it last? What keeps the change going?",widget=forms.Textarea,required=False)
    beneficiary_quote = forms.CharField(label="Beneficiary quote (optional; only with their permission)",widget=forms.Textarea,required=False)
    quote_permission = forms.BooleanField(label="I have permission to use this quote",required=False)
    evidence_links = forms.CharField(label="Evidence links (optional; one http/https URL per line, up to five links)",help_text="Check that anyone with each link can open it. No uploads; shortlisted finalists are asked for a photo by email.",widget=forms.Textarea,required=False)
    contact_permission = forms.BooleanField(label="I agree to be contacted about this entry",required=False)
    accuracy_consent = forms.BooleanField(label="I confirm the evidence is accurate and I have permission to share it",required=False)
    publication_consent = forms.BooleanField(label="Optional: you may publish my approved shortlist/winner profile and quote",required=False)
    website = forms.CharField(required=False,widget=forms.HiddenInput)
    def __init__(self,*args,entry,final=False,**kwargs):
        self.entry,self.final = entry,final
        super().__init__(*args,**kwargs)
        from .models import Evidence
        self.fields["remove_evidence"]=forms.ModelMultipleChoiceField(queryset=Evidence.objects.filter(nomination=entry),required=False,widget=forms.CheckboxSelectMultiple,label="Remove saved evidence or photo")
        for index,question in enumerate(entry.question_snapshot):
            self.fields[f"category_{index}"] = forms.CharField(label=question,widget=forms.Textarea,required=final)
        self.word_limits=dict(entry.edition.response_word_limits)
        limits=entry.question_limits_snapshot or entry.category.question_word_limits
        self.word_limits.update({f"category_{i}":limits[i] if i<len(limits) else 200 for i in range(len(entry.question_snapshot))})
        for name in self.word_limits:
            self.fields[name].widget.attrs.update({"rows":4,"data-word-limit":self.word_limits[name],"maxlength":20000})
            self.fields[name].validators.append(MaxLengthValidator(20000))
        for name in (*CORE_ANSWERS,"contact_permission","accuracy_consent"):
            self.fields[name].required=final
        if entry.category.special_requirement=="age":
            self.fields["age"]=forms.IntegerField(label="Age (must be 16 to 25)",min_value=16,max_value=25,required=final,error_messages={"min_value":"You must be between 16 and 25.","max_value":"You must be between 16 and 25."})
        if entry.category.special_requirement=="partners":
            self.fields["partner_contacts"]=forms.CharField(label="Partner contacts",widget=forms.Textarea,required=False,help_text="At least two: one organisation name | contact email per line.")
    def clean(self):
        data=super().clean()
        if data.get("website"):
            self.add_error("website","Please leave this field empty.")
        for key,limit in self.word_limits.items():
            if len(data.get(key,"").split())>limit:
                self.add_error(key,f"Use no more than {limit} words.")
        if data.get("beneficiary_quote") and not data.get("quote_permission"):
            self.add_error("quote_permission","Please confirm permission to use this quote, or remove it.")
        links=[line.strip() for line in data.get("evidence_links","").splitlines() if line.strip()]
        validator=URLValidator(schemes=["http","https"])
        for link in links:
            try:
                validator(link)
            except ValidationError:
                self.add_error("evidence_links","Enter a valid http or https evidence URL.")
                break
        if len(links)>5:
            self.add_error("evidence_links","Use up to five evidence links.")
        data["evidence_links"]=links
        if self.entry.category.special_requirement=="partners":
            contacts=[line.strip() for line in data.get("partner_contacts","").splitlines() if line.strip()]
            if self.final and len(contacts)<2:
                self.add_error("partner_contacts","Enter at least two partner contacts.")
            names=[]
            for contact in contacts:
                try:
                    name,email=contact.split("|",1)
                    if not name.strip():
                        raise ValueError()
                    validate_email(email.strip())
                    names.append(name.strip().lower())
                except (ValueError,ValidationError):
                    self.add_error("partner_contacts","Use one organisation name | valid contact email per line.")
            if self.final and len(set(names))<2:
                self.add_error("partner_contacts","Enter at least two partner contacts from different organisations.")
        if self.files:
            self.add_error(None,"No file uploads are accepted. Use evidence links instead.")
        data["evidence_files"]=[]
        return data


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected=True
class MultipleFileField(forms.FileField):
    widget=MultipleFileInput
    def clean(self,data,initial=None):
        if not data:
            return []
        return [super(MultipleFileField,self).clean(item,initial) for item in (data if isinstance(data,(list,tuple)) else [data])]

class FestivalInterestForm(forms.Form):
    group_name=forms.CharField(label="Group or community name",max_length=180)
    contact_name=forms.CharField(label="Contact name",max_length=180)
    email=forms.EmailField(label="Contact email")
    contributions=forms.MultipleChoiceField(label="What would you like to share?",choices=[("music","Music"),("dance","Dance"),("food","Food"),("craft","Craft"),("story","Stories"),("volunteer","Volunteering"),("other","Something else")],widget=forms.CheckboxSelectMultiple)
    notes=forms.CharField(label="Tell us more (optional)",required=False,max_length=3000,widget=forms.Textarea)
    consent=forms.BooleanField(label="I agree to the privacy notice and to be contacted about this interest")
    website=forms.CharField(required=False,widget=forms.HiddenInput)
    def clean_website(self):
        if self.cleaned_data.get("website"):
            raise forms.ValidationError("Please leave this field empty.")
        return ""


from .models import Outbox
class OutboxEditForm(forms.ModelForm):
    class Meta:
        model=Outbox
        fields=["recipient","custom_subject","custom_body"]
        widgets={"custom_body":forms.Textarea(attrs={"rows":8})}
    def clean_custom_subject(self):
        subject=self.cleaned_data.get("custom_subject","")
        if "\r" in subject or "\n" in subject:
            raise forms.ValidationError("Subject must be one line.")
        return subject
