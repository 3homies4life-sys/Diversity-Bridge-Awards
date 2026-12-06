from django import forms
from django.contrib import admin,messages
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils.html import format_html
from . import models
from .services import transition_status,renew_private_link
admin.site.site_header="Diversity Bridge Awards management"
admin.site.site_title="Awards management"
admin.site.index_title="Content, entries and communications"

class CategoryEditor(forms.ModelForm):
    question_1=forms.CharField(label="Judging question 1",widget=forms.Textarea(attrs={"rows":2}))
    question_2=forms.CharField(label="Judging question 2",widget=forms.Textarea(attrs={"rows":2}))
    question_3=forms.CharField(label="Judging question 3",widget=forms.Textarea(attrs={"rows":2}))
    question_limit_1=forms.IntegerField(label="Question 1 answer word limit",min_value=1,max_value=1000)
    question_limit_2=forms.IntegerField(label="Question 2 answer word limit",min_value=1,max_value=1000)
    question_limit_3=forms.IntegerField(label="Question 3 answer word limit",min_value=1,max_value=1000)
    tags=forms.MultipleChoiceField(choices=[("people","People"),("young","Young people"),("organisations","Organisations"),("partnerships","Partnerships")],widget=forms.CheckboxSelectMultiple,required=False)
    class Meta:
        model=models.Category
        exclude=["judging_questions","question_word_limits"]
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        questions=self.instance.judging_questions or ["", "", ""]
        limits=self.instance.question_word_limits or [200,200,200]
        for i in range(3):
            self.fields[f"question_{i+1}"].initial=questions[i] if i<len(questions) else ""
            self.fields[f"question_limit_{i+1}"].initial=limits[i] if i<len(limits) else 200
    def clean(self):
        data=super().clean()
        if all(f"question_{i+1}" in data for i in range(3)):
            self.instance.judging_questions=[data[f"question_{i+1}"] for i in range(3)]
        if all(f"question_limit_{i+1}" in data for i in range(3)):
            self.instance.question_word_limits=[data[f"question_limit_{i+1}"] for i in range(3)]
        return data
    def _update_errors(self,errors):
        # Model validation can name JSON fields replaced by the visible controls.
        from django.core.exceptions import NON_FIELD_ERRORS
        if hasattr(errors,"error_dict"):
            mapped={}
            for field,values in errors.error_dict.items():
                mapped.setdefault(field if field in self.fields else NON_FIELD_ERRORS,[]).extend(values)
            errors=ValidationError(mapped)
        super()._update_errors(errors)

@admin.register(models.Category)
class CategoryAdmin(admin.ModelAdmin):
    form=CategoryEditor
    list_display=["position","name","edition","object_type","special_requirement"]
    list_filter=["edition","object_type","special_requirement"]
    search_fields=["name"]
    ordering=["edition","position"]

class SiteContentEditor(forms.ModelForm):
    class Meta:
        model=models.SiteContent
        fields="__all__"
    def clean_award_story_heading(self):
        # Native HTML textareas submit CRLF; keep the source/default line breaks stable.
        return self.cleaned_data.get("award_story_heading", "").replace("\r\n", "\n").replace("\r", "\n")
    def clean_welcome_languages(self):
        value=self.cleaned_data.get("welcome_languages")
        return [] if value is None else value
    def clean(self):
        data=super().clean()
        from .uploads import validate_private_file
        for name in ("story_stone_image","keystone_image","bridge_scene_image","story_stone_front_image","keystone_front_image"):
            image=data.get(name)
            if image and hasattr(image,"content_type"):
                try:
                    data[name]=validate_private_file(image,photo=True)
                except ValidationError as exc:
                    self.add_error(name,exc)
            if image and not data.get(name+"_alt", "").strip():
                self.add_error(name+"_alt","Describe the image for people who cannot see it.")
        return data

@admin.register(models.SiteContent)
class SiteContentAdmin(admin.ModelAdmin):
    form=SiteContentEditor
    def has_add_permission(self,request):
        return not models.SiteContent.objects.exists() and super().has_add_permission(request)
    def has_delete_permission(self,request,obj=None):
        return False

@admin.register(models.Edition)
class EditionAdmin(admin.ModelAdmin):
    exclude=["retention_days","reminder_days","allow_uploads","answer_word_limit"]
    list_display=["label","year","is_current","nominations_open","results_stage"]
    def get_form(self,request,obj=None,**kwargs):
        form=super().get_form(request,obj,**kwargs)
        form.base_fields["retention_policy_confirmed"].help_text="Explicitly approve erasure of private nominations, responses, contacts, evidence, email captures and logs six calendar months after the confirmed Awards Night date. Only already approved, consenting public shortlist/finalist/winner profiles survive. Backups/exports require separate handling. No worker is activated by saving."
        form.base_fields["reminder_offsets"].help_text="Proposed days before the response deadline: [7, 2]. Reminders and the polite overdue note remain disabled until reminders_confirmed and a deadline are approved."
        form.base_fields["reminders_confirmed"].help_text="Approve reminder timing and deadline lifecycle notes; does not start a worker."
        return form

class ProgrammeInline(admin.TabularInline):
    model=models.ProgrammeItem
    extra=0
@admin.register(models.Event)
class EventAdmin(admin.ModelAdmin):
    list_display=["title","edition","event_date","ticket_provider","ticket_sales_open"]
    list_filter=["edition","kind"]
    inlines=[ProgrammeInline]

@admin.register(models.ProgrammeItem)
class ProgrammeAdmin(admin.ModelAdmin):
    list_display=["event","position","time_label","title"]
    list_filter=["event__edition","event"]

class LogoEditor(forms.ModelForm):
    class Meta:
        fields="__all__"
    def clean_logo(self):
        logo=self.cleaned_data.get("logo")
        if logo and hasattr(logo,"content_type"):
            from .uploads import validate_private_file
            return validate_private_file(logo,photo=True)
        return logo

@admin.register(models.Sponsor)
class SponsorAdmin(admin.ModelAdmin):
    form=LogoEditor
    list_display=["name","edition","slot_type","category"]
    list_filter=["edition","slot_type"]
@admin.register(models.Supporter)
class SupporterAdmin(admin.ModelAdmin):
    form=LogoEditor
    list_display=["name","edition"]
    list_filter=["edition"]
@admin.register(models.MakerCredit)
class MakerAdmin(admin.ModelAdmin):
    list_display=["name","edition","approved"]
    list_filter=["edition","approved"]
class PrivateAuditAdmin(admin.ModelAdmin):
    # Deletion erases personal audit payloads. Never manufacture a new one from
    # the admin's cached single/bulk selection after erasure already completed.
    def log_deletion(self,request,obj,object_repr):
        pass
    def log_deletions(self,request,queryset):
        pass

class GuardedPrivateAdmin(PrivateAuditAdmin):
    """Save and audit together, never via Django's stale whole-instance fallback."""
    def _changeform_view(self,request,object_id,form_url,extra_context):
        from django.http import HttpResponse
        from .admin_edits import PrivateEditConflict
        try:
            return super()._changeform_view(request,object_id,form_url,extra_context)
        except PrivateEditConflict:
            # Catch INSIDE Django's outer request transaction. A concurrent
            # erasure/reopen simulated on this connection must not be rolled back.
            return HttpResponse("Record changed, was deleted or is no longer eligible. No changes saved; reload the record.",status=409)
    def save_model(self,request,obj,form,change):
        from .admin_edits import guarded_private_admin_save
        def audit(current):
            message=self.construct_change_message(request,form,[],add=not change) if form is not None else []
            if change:
                admin.ModelAdmin.log_change(self,request,current,message)
            else:
                admin.ModelAdmin.log_addition(self,request,current,message)
        guarded_private_admin_save(obj,change=change,audit=audit)
    def log_change(self,request,obj,message):
        # The only audit was already written under the mutation's locks.
        pass
    def log_addition(self,request,obj,message):
        pass

@admin.register(models.Result)
class ResultAdmin(GuardedPrivateAdmin):
    list_display=["name","edition","category","kind","approved"]
    list_filter=["edition","category","kind","approved"]
    search_fields=["name"]

class ReadonlyPrivateAdmin(PrivateAuditAdmin):
    """Readonly fields do not stop Django saving a stale ModelForm instance."""
    def save_model(self,request,obj,form,change):
        # Mutations belong to the explicitly guarded workflow services/actions.
        # Never UPDATE (or INSERT a concurrently deleted private record).
        pass
    def log_change(self,request,obj,message):
        # Even an empty ordinary POST must not recreate erased audit payloads.
        pass

@admin.register(models.Nomination)
class NominationAdmin(ReadonlyPrivateAdmin):
    list_display=["id","nominee_name","category","edition","status","created_at","manage_entry"]
    list_filter=["edition","category","status","anonymised_at"]
    search_fields=["nominee_name","nominee_email","nominator_name"]
    readonly_fields=[f.name for f in models.Nomination._meta.fields]+["manage_entry"]
    actions=["shortlist","finalise","award_winner","reopen"]
    def has_add_permission(self,request):
        return False
    @admin.display(description="Workflow")
    def manage_entry(self,obj):
        return format_html('<a href="{}">Review / status / export / deletion</a>',reverse("organiser_detail",args=[obj.pk]))
    def transition(self,request,queryset,status):
        for entry in queryset:
            try:
                transition_status(entry,status)
                self.message_user(request,f"#{entry.pk}: updated",messages.SUCCESS)
            except ValidationError as exc:
                self.message_user(request,f"#{entry.pk}: {'; '.join(exc.messages)}",messages.ERROR)
    @admin.action(description="Move completed entries to Shortlisted")
    def shortlist(self,request,queryset):
        self.transition(request,queryset,"shortlisted")
    @admin.action(description="Move shortlisted entries to Finalist and queue private news")
    def finalise(self,request,queryset):
        self.transition(request,queryset,"finalist")
    @admin.action(description="Move finalists to Winner (does not publish)")
    def award_winner(self,request,queryset):
        self.transition(request,queryset,"winner")
    @admin.action(description="Reopen response for corrections; revoke previous link and publication approval")
    def reopen(self,request,queryset):
        for entry in queryset:
            try:
                renew_private_link(entry,reopen=True)
                self.message_user(request,f"#{entry.pk}: new invitation queued; previous link revoked.")
            except ValidationError as exc:
                self.message_user(request,"; ".join(exc.messages),messages.ERROR)

@admin.register(models.NomineeResponse)
class ResponseAdmin(ReadonlyPrivateAdmin):
    list_display=["nomination","completed_at","publication_consent"]
    readonly_fields=[f.name for f in models.NomineeResponse._meta.fields]
    def has_add_permission(self,request):
        return False
    def has_delete_permission(self,request,obj=None):
        return False

@admin.register(models.Evidence)
class EvidenceAdmin(ReadonlyPrivateAdmin):
    list_display=["nomination","kind","original_name","download"]
    readonly_fields=["nomination","kind","original_name","content_type","uploaded_at","download"]
    exclude=["file"]
    def has_add_permission(self,request):
        return False
    def download(self,obj):
        return format_html('<a href="{}">Protected download</a>',reverse("staff_evidence",args=[obj.pk]))

@admin.register(models.FestivalInterest)
class FestivalAdmin(GuardedPrivateAdmin):
    list_display=["group_name","contact_name","email","edition","created_at"]
    list_filter=["edition","created_at"]
    search_fields=["group_name","contact_name","email"]
    readonly_fields=["fingerprint","created_at"]
    def has_add_permission(self,request):
        return False
@admin.register(models.JudgeAssignment)
class JudgeAssignmentAdmin(admin.ModelAdmin):
    list_display=["judge","category"]
    list_filter=["category__edition","category"]
@admin.register(models.ConflictFlag)
class ConflictAdmin(ReadonlyPrivateAdmin):
    list_display=["judge","nomination","created_at"]
    readonly_fields=["judge","nomination","note","created_at"]
    def has_add_permission(self,request):
        return False

@admin.register(models.EmailTemplate)
class EmailTemplateAdmin(admin.ModelAdmin):
    list_display=["key","subject","active"]
    readonly_fields=["key"]
    def has_add_permission(self,request):
        return False
    def has_delete_permission(self,request,obj=None):
        return False
@admin.register(models.Outbox)
class OutboxAdmin(GuardedPrivateAdmin):
    list_display=["kind","recipient","state","attempts","created_at","review"]
    list_filter=["state","kind"]
    readonly_fields=[f.name for f in models.Outbox._meta.fields if f.name not in {"recipient","custom_subject","custom_body"}]+["review"]
    def get_readonly_fields(self,request,obj=None):
        fields=list(super().get_readonly_fields(request,obj))
        if obj and obj.state not in {"queued","failed"}:
            fields += ["recipient","custom_subject","custom_body"]
        return fields
    def has_add_permission(self,request):
        return False

    def review(self,obj):
        return format_html('<a href="{}">Preview / captured copy / retry</a>',reverse("outbox_detail",args=[obj.pk]))
