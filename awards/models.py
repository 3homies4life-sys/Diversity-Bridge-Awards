
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

def public_art_upload(instance, filename):
    import uuid
    return f"public-art/{uuid.uuid4().hex}.png"

class SiteContent(models.Model):
    brand_name = models.CharField(max_length=160, default="Diversity Bridge Awards")
    hero_title = models.CharField(max_length=250, blank=True)
    hero_intro = models.TextField(blank=True)
    about_intro = models.TextField(blank=True)
    welcome_note = models.TextField(blank=True)
    welcome_languages = models.JSONField(default=list, blank=True)
    contact_email = models.EmailField(blank=True)
    phone = models.CharField(max_length=80, blank=True)
    charity_number = models.CharField(max_length=80, blank=True)
    postal_address = models.CharField('Public postal address', max_length=500, blank=True, default='First Floor, Office 20, Balmoral Hub, Building 1, Balmoral Business Park, Loriston, Aberdeen, AB12 3JG')
    charity_website_url = models.URLField('Charity website link', blank=True, default='https://www.diversitybridge.org.uk/')
    youtube_url = models.URLField('YouTube profile link', blank=True, default='https://www.youtube.com/@DiversityBridgeSCIO')
    facebook_url = models.URLField('Facebook profile link', blank=True, default='https://www.facebook.com/profile.php?id=61557907528451')
    linkedin_url = models.URLField('LinkedIn profile link', blank=True, default='https://www.linkedin.com/company/diversity-bridge-scotland/')
    x_url = models.URLField('X profile link', blank=True, default='https://x.com/DiverbridgeSCIO')
    instagram_url = models.URLField('Instagram profile link', blank=True, default='https://www.instagram.com/diversitybridgescio/')
    award_story_eyebrow = models.CharField('Award story introduction label', blank=True, default='The things that hold a bridge together', help_text='Public Awards story copy. Replace provisional material claims only after client approval.', max_length=250)
    award_story_heading = models.TextField('Award story heading', blank=True, default='Nine stones.\nOne keystone.', help_text='Plain text; line breaks are kept. Update only with client-approved wording.')
    award_story_intro = models.TextField('Award story introduction', blank=True, default='A bridge needs stones to walk on and a keystone to hold it together. These award-object concepts connect the city’s granite with the work of its communities.', help_text='Public Awards story copy. Replace provisional material claims only after client approval.')
    story_stone_eyebrow = models.CharField('Story Stone label', blank=True, default='Awards 01 to 09 · Concept', help_text='Public Awards story copy. Replace provisional material claims only after client approval.', max_length=250)
    story_stone_heading = models.CharField('Story Stone heading', blank=True, default='The Story Stone', help_text='Public Awards story copy. Replace provisional material claims only after client approval.', max_length=250)
    keystone_eyebrow = models.CharField('Keystone label', blank=True, default='Award 10 · Lifetime contribution · Concept', help_text='Public Awards story copy. Replace provisional material claims only after client approval.', max_length=250)
    keystone_heading = models.CharField('Keystone heading', blank=True, default='The Keystone', help_text='Public Awards story copy. Replace provisional material claims only after client approval.', max_length=250)
    award_concept_note = models.TextField('Award materials and concept note', blank=True, default='The objects are concepts until Diversity Bridge commissions the makers. The brief describes reclaimed Aberdeen granite and Scottish oak; the newer prototype explores granite-effect acrylic with navy bases. Final materials and design await client approval. No commission or maker credit has been invented.', help_text='Public Awards story copy. Replace provisional material claims only after client approval.')
    story_stone_copy = models.TextField(blank=True)
    keystone_copy = models.TextField(blank=True)
    maker_ethics_copy = models.TextField(blank=True)
    story_stone_image = models.ImageField(upload_to=public_art_upload,blank=True)
    story_stone_image_alt = models.CharField(max_length=250,blank=True)
    keystone_image = models.ImageField(upload_to=public_art_upload,blank=True)
    keystone_image_alt = models.CharField(max_length=250,blank=True)
    bridge_scene_image = models.ImageField("Bridge scene artwork", upload_to=public_art_upload, blank=True, help_text="Optional public bridge drawing: JPEG or PNG, up to 5 MiB. Images are validated and re-encoded. Clear to restore the existing drawing. Never upload private nominee evidence here.")
    bridge_scene_image_alt = models.CharField("Bridge scene alternative text", max_length=250, blank=True, help_text="Required when artwork is supplied; describe it in no more than 250 characters.")
    story_stone_front_image = models.ImageField('Story Stone front view', upload_to=public_art_upload, blank=True)
    story_stone_front_image_alt = models.CharField('Story Stone front view alternative text', max_length=250, blank=True)
    keystone_front_image = models.ImageField('Keystone front view', upload_to=public_art_upload, blank=True)
    keystone_front_image_alt = models.CharField('Keystone front view alternative text', max_length=250, blank=True)
    bridge_scene_caption = models.CharField('Full set caption', max_length=350, blank=True, default='The full set: nine Story Stones in front of the Keystone.')
    story_stone_caption = models.CharField('Story Stone caption', max_length=350, blank=True, default='The Story Stone.')
    story_stone_front_caption = models.CharField('Story Stone front view caption', max_length=350, blank=True, default='The Story Stone.')
    keystone_caption = models.CharField('Keystone caption', max_length=350, blank=True, default='The Keystone: nine stones and a brass wedge.')
    keystone_front_caption = models.CharField('Keystone front view caption', max_length=350, blank=True, default='The Keystone: nine stones and a brass wedge.')

    @property
    def story_stone_front_image_url(self):
        from django.urls import reverse
        return reverse('public_art', args=['story-stone-front']) if self.story_stone_front_image else ''

    @property
    def keystone_front_image_url(self):
        from django.urls import reverse
        return reverse('public_art', args=['keystone-front']) if self.keystone_front_image else ''

    @property
    def phone_uri(self):
        """Build a safe, editable UK/international click-to-call destination."""
        import re
        number = re.sub(r'[\s().-]', '', self.phone or '')
        if number.startswith('00'):
            number = '+' + number[2:]
        elif number.startswith('0') and len(number) == 11:
            number = '+44' + number[1:]
        if not re.fullmatch(r'\+?[0-9]{7,15}', number):
            return ''
        return 'tel:' + number

    @property
    def bridge_scene_image_url(self):
        from django.urls import reverse
        return reverse("public_art",args=["bridge-scene"]) if self.bridge_scene_image else ""
    @property
    def story_stone_image_url(self):
        from django.urls import reverse
        return reverse("public_art",args=["story-stone"]) if self.story_stone_image else ""
    @property
    def keystone_image_url(self):
        from django.urls import reverse
        return reverse("public_art",args=["keystone"]) if self.keystone_image else ""
    def clean(self):
        if self.welcome_languages is None:
            self.welcome_languages=[]
        if not isinstance(self.welcome_languages,list) or any(
            not isinstance(pair,list) or len(pair)!=2 or
            any(not isinstance(value,str) or not value.strip() for value in pair)
            for pair in self.welcome_languages
        ):
            raise ValidationError({"welcome_languages":"Enter a list of [language, welcome word] pairs, with two non-empty strings per pair."})
    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)
    def __str__(self):
        return self.brand_name

def default_nomination_limits():
    return {"what_changed":150,"who_benefited":75,"how_known":75}

def default_response_limits():
    return {"what_changed":300,"who_benefited":150,"how_known":200,"will_last":150,"beneficiary_quote":20}

def default_alert_recipients():
    return {key:"bridgebuilders@diversitybridge.org.uk" for key in ("organiser_nomination","organiser_complete","organiser_decline","organiser_festival")}

def default_reminder_offsets():
    return [7,2]

def default_category_limits():
    return [200,200,200]

def validate_limits(value, defaults):
    valid = isinstance(value,dict) and set(value)==set(defaults) if isinstance(defaults,dict) else isinstance(value,list) and len(value)==len(defaults)
    limits=value.values() if isinstance(value,dict) else value if isinstance(value,list) else []
    if not valid or any(type(n) is not int or not 1<=n<=10000 for n in limits):
        raise ValidationError("Each question needs a whole-number word limit between 1 and 10000, with the existing question keys/order preserved.")

class Edition(models.Model):
    alert_recipients = models.JSONField(default=default_alert_recipients)
    reply_to_email = models.EmailField(default="bridgebuilders@diversitybridge.org.uk")
    nomination_word_limits = models.JSONField(default=default_nomination_limits)
    response_word_limits = models.JSONField(default=default_response_limits)
    def clean(self):
        from django.core.validators import validate_email
        if not isinstance(self.reminder_offsets,list) or any(type(n) is not int or not 1<=n<=365 for n in self.reminder_offsets) or len(self.reminder_offsets)!=len(set(self.reminder_offsets)):
            raise ValidationError({"reminder_offsets":"Enter distinct whole-number days before the deadline (1 to 365). Proposed timings are 7 and 2; explicit confirmation is required."})
        if not isinstance(self.alert_recipients,dict) or set(self.alert_recipients)!=set(default_alert_recipients()):
            raise ValidationError({"alert_recipients":"Keep one recipient address for each documented organiser alert type."})
        for address in self.alert_recipients.values():
            try:
                validate_email(address)
            except ValidationError:
                raise ValidationError({"alert_recipients":"Enter valid email addresses for all organiser alert types."})
        for field,defaults in (("nomination_word_limits",default_nomination_limits()),("response_word_limits",default_response_limits())):
            try:
                validate_limits(getattr(self,field),defaults)
            except ValidationError as exc:
                raise ValidationError({field:exc.messages})
    slug = models.SlugField(unique=True)
    label = models.CharField(max_length=160)
    year = models.PositiveIntegerField(null=True, blank=True)
    is_current = models.BooleanField(default=True)
    nominations_open = models.BooleanField(default=False)
    nomination_deadline = models.DateTimeField(null=True, blank=True)
    response_deadline = models.DateTimeField(null=True, blank=True)
    judging_timing = models.TextField("Judging timing", blank=True, default="Judging timing is still to be confirmed. Organisers will share the approved schedule.", help_text="Approved judging schedule for completion receipts, using {judging_timing}. Leave the pending wording until the client confirms it; no dates are inferred.")
    festival_showcase_details = models.TextField("Festival showcase details", blank=True, default="Festival showcase arrangements are still to be confirmed. Organisers will share the approved details privately.", help_text="Approved private Festival showcase arrangements for {festival_showcase_details} in finalist news. Saving does not publish results or send email.")
    reminder_offsets = models.JSONField(default=default_reminder_offsets)
    reminders_confirmed = models.BooleanField(default=False)
    reminder_days = models.PositiveIntegerField(null=True, blank=True)
    awards_night_date = models.DateField(null=True,blank=True,help_text="Confirmed Awards Night date: six calendar months after this date, the explicitly approved policy may purge private data. No date is inferred.")
    retention_days = models.PositiveIntegerField(null=True, blank=True)
    retention_policy_confirmed = models.BooleanField(default=False)
    results_stage = models.CharField(max_length=12, choices=[("pending","Not published"),("finalists","Finalists"),("winners","Winners")], default="pending")
    answer_word_limit = models.PositiveIntegerField(default=300)
    allow_uploads = models.BooleanField(default=False)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["is_current"], condition=Q(is_current=True), name="one_current_edition")]
    def __str__(self):
        return self.label
    def accepts_nominations(self):
        now = timezone.now()
        if settings.DEBUG and not self.nomination_deadline:
            return True
        return bool(self.nominations_open and self.nomination_deadline and self.response_deadline and now <= self.nomination_deadline <= self.response_deadline)

class Category(models.Model):
    question_word_limits = models.JSONField(default=default_category_limits)
    edition = models.ForeignKey(Edition, on_delete=models.CASCADE)
    slug = models.SlugField()
    position = models.PositiveIntegerField(default=1)
    name = models.CharField(max_length=200)
    audience = models.CharField(max_length=150, blank=True)
    tags = models.JSONField(default=list)
    summary = models.TextField(blank=True)
    description = models.TextField(blank=True)
    judging_questions = models.JSONField(default=list)
    object_type = models.CharField(max_length=12, choices=[("stone","Story Stone"),("keystone","Keystone")], default="stone")
    special_requirement = models.CharField(max_length=12, blank=True, choices=[("","None"),("age","Age 16 to 25"),("partners","Partner contacts")])
    class Meta:
        verbose_name_plural = "Categories"
        ordering = ["position", "pk"]
        constraints = [models.UniqueConstraint(fields=["edition","slug"], name="category_slug_per_edition")]
    def clean(self):
        validate_limits(self.question_word_limits,default_category_limits())
        if not isinstance(self.judging_questions, list) or len(self.judging_questions) != 3 or any(not isinstance(q,str) or not q.strip() for q in self.judging_questions):
            raise ValidationError({"judging_questions":"Enter exactly three non-empty question strings."})
        if not isinstance(self.tags,list) or any(t not in {"people","young","organisations","partnerships"} for t in self.tags):
            raise ValidationError({"tags":"Use people, young, organisations or partnerships tags."})
    def __str__(self):
        return self.name

class Event(models.Model):
    edition = models.ForeignKey(Edition, on_delete=models.CASCADE)
    kind = models.CharField(max_length=12, choices=[("festival","Festival"),("awards","Awards Night")])
    title = models.CharField(max_length=160)
    event_date = models.DateTimeField(null=True, blank=True)
    venue = models.CharField(max_length=250, blank=True)
    dress_code = models.CharField("Dress code", max_length=500, blank=True, default='black tie, or your own tradition’s finest. Kilts, agbada, saris and gele all welcome.', help_text="Awards Night clothing guidance, shown beside ticket booking and in the evening details. Confirm the wording with the client; Festival may leave this blank.")
    access_details = models.TextField(blank=True)
    price_label = models.CharField(max_length=160, blank=True)
    ticket_provider = models.CharField(max_length=12, choices=[("none","Not selected"),("luma","Luma"),("eventbrite","Eventbrite")], default="none")
    provider_event_id = models.CharField(max_length=150, blank=True)
    ticket_sales_open = models.BooleanField(default=False)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["edition","kind"], name="one_event_kind_per_edition")]
    def clean(self):
        import re
        if self.provider_event_id:
            pattern = r"[0-9]+" if self.ticket_provider == "eventbrite" else r"[A-Za-z0-9_-]+"
            if self.ticket_provider == "none" or not re.fullmatch(pattern,self.provider_event_id):
                raise ValidationError({"provider_event_id":"Enter the provider's event identifier, not a URL or embed code."})
        if self.ticket_sales_open and (not self.provider_event_id or self.ticket_provider == "none"):
            raise ValidationError("Configure a provider and event identifier before opening ticketing.")
    @property
    def ticket_embed_url(self):
        try:
            self.clean()
        except ValidationError:
            return ""
        if not self.ticket_sales_open:
            return ""
        if self.ticket_provider == "luma":
            return "https://lu.ma/embed/event/" + self.provider_event_id + "/simple"
        if self.ticket_provider == "eventbrite":
            return "https://www.eventbrite.co.uk/tickets-external?eid=" + self.provider_event_id + "&ref=etckt"
        return ""
    def __str__(self):
        return self.title

class ProgrammeItem(models.Model):
    event = models.ForeignKey(Event, on_delete=models.CASCADE)
    time_label = models.CharField(max_length=60)
    title = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    position = models.PositiveIntegerField(default=1)
    class Meta:
        ordering = ["position","pk"]
    def __str__(self):
        return self.title

class Sponsor(models.Model):
    edition = models.ForeignKey(Edition, on_delete=models.CASCADE)
    slot_type = models.CharField(max_length=12, choices=[("headline","Headline"),("category","Category")])
    category = models.ForeignKey(Category, null=True, blank=True, on_delete=models.PROTECT)
    name = models.CharField(max_length=180)
    logo = models.ImageField(upload_to="public-logos/", blank=True)
    link = models.URLField(blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["edition","slot_type"],condition=Q(slot_type__in=["headline","festival"]), name="one_named_sponsor_slot"),models.UniqueConstraint(fields=["edition","category"],condition=Q(slot_type="category"), name="one_sponsor_per_category")]
    def clean(self):
        if self.slot_type not in {"headline","category"}:
            raise ValidationError({"slot_type":"Separate Festival sponsorship is retired. This legacy record is preserved; agree reassignment with the organiser."})
        if self.slot_type == "category" and not self.category_id:
            raise ValidationError({"category": "Choose the award this partner supports."})
        if self.slot_type == "category" and self.category_id not in list(Category.objects.filter(edition_id=self.edition_id,object_type="stone").order_by("position","pk").values_list("pk",flat=True)[:9]):
            raise ValidationError({"category":"Only the nine Story Stone partner slots in award order are available."})
        if self.slot_type == "category" and (not self.category or self.category.edition_id != self.edition_id or self.category.object_type != "stone"):
            raise ValidationError({"category":"Choose a Story Stone category in this edition (nine available)."})
        if self.slot_type != "category" and self.category_id:
            raise ValidationError({"category":"Only category slots may have a category."})
    @property
    def kind(self):
        return self.slot_type
    @property
    def logo_url(self):
        from django.urls import reverse
        return reverse("public_logo", args=["sponsor",self.pk]) if self.logo else ""
    def __str__(self):
        return self.name

class Supporter(models.Model):
    edition = models.ForeignKey(Edition, on_delete=models.CASCADE)
    name = models.CharField(max_length=180)
    logo = models.ImageField(upload_to="public-logos/", blank=True)
    link = models.URLField(blank=True)
    @property
    def logo_url(self):
        from django.urls import reverse
        return reverse("public_logo", args=["supporter",self.pk]) if self.logo else ""
    def __str__(self):
        return self.name

class MakerCredit(models.Model):
    edition = models.ForeignKey(Edition,on_delete=models.CASCADE)
    name = models.CharField(max_length=180)
    description = models.TextField(blank=True)
    link = models.URLField(blank=True)
    approved = models.BooleanField(default=False)
    def __str__(self):
        return self.name



class Nomination(models.Model):
    class Status(models.TextChoices):
        NOMINATED = "nominated", "Nominated"
        EMAILED = "emailed", "Nominee emailed"
        COMPLETE = "complete", "Form complete"
        DECLINED = "declined", "Declined"
        SHORTLISTED = "shortlisted", "Shortlisted"
        FINALIST = "finalist", "Finalist"
        WINNER = "winner", "Winner"
    edition = models.ForeignKey(Edition,on_delete=models.PROTECT)
    category = models.ForeignKey(Category,on_delete=models.PROTECT)
    nominee_name = models.CharField(max_length=180)
    nominee_email = models.EmailField()
    nominee_organisation = models.CharField(max_length=180, blank=True)
    nominator_relationship = models.CharField(max_length=180, blank=True)
    nominator_name = models.CharField(max_length=180)
    nominator_email = models.EmailField()
    nomination_answers = models.JSONField(default=dict)
    question_snapshot = models.JSONField(default=list)
    question_limits_snapshot = models.JSONField(default=list,blank=True)
    self_nomination = models.BooleanField(default=False)
    name_permission = models.BooleanField(default=False)
    consent = models.BooleanField(default=False)
    status = models.CharField(max_length=12,choices=Status.choices,default=Status.NOMINATED)
    fingerprint = models.CharField(max_length=64,unique=True)
    token_digest = models.CharField(max_length=64,unique=True,null=True,blank=True)
    token_expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    anonymised_at = models.DateTimeField(null=True,blank=True)
    def __str__(self):
        return f"Nomination #{self.pk} — {self.category}"
    @property
    def is_complete(self):
        return self.status in {self.Status.COMPLETE,self.Status.SHORTLISTED,self.Status.FINALIST,self.Status.WINNER} and hasattr(self,"response") and self.response.completed_at is not None

class EmailTemplate(models.Model):
    key = models.SlugField(unique=True)
    subject = models.CharField(max_length=240)
    body = models.TextField(help_text="Plain text; use {nominee_name}, {category}, {private_url}, {deadline}, {nominator_attribution}, {reference}, {group_name}, {site_name}, {judging_timing} or {festival_showcase_details}. Unknown placeholders are rejected.")
    active = models.BooleanField(default=True)
    def clean(self):
        from .mailing import render_email
        try:
            render_email(self,{})
        except (ValueError,KeyError,IndexError) as exc:
            raise ValidationError(str(exc))
    def __str__(self):
        return self.key

class Outbox(models.Model):
    festival_interest = models.ForeignKey("FestivalInterest",null=True,blank=True,on_delete=models.CASCADE)
    nomination = models.ForeignKey(Nomination,null=True,blank=True,on_delete=models.CASCADE)
    kind = models.SlugField()
    recipient = models.EmailField()
    dedupe_key = models.CharField(max_length=200,unique=True)
    context = models.JSONField(default=dict)
    custom_subject = models.CharField(max_length=240,blank=True,help_text="Optional one-message override, plain text; blank uses the email template.")
    custom_body = models.TextField(blank=True,help_text="Optional one-message override, plain text; blank uses the email template.")
    state = models.CharField(max_length=12,choices=[("queued","Queued"),("processing","Processing"),("captured","Captured locally — not sent"),("sent","Sent via SMTP"),("failed","Failed")],default="queued")
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    processed_at = models.DateTimeField(null=True,blank=True)
    last_error = models.CharField(max_length=200,blank=True)
    capture_path = models.CharField(max_length=200,blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ["-created_at"]
    def save(self, *args, **kwargs):
        # Existing jobs are mutated only by conditional, field-only service updates.
        # Django's ordinary save() can INSERT a deleted stale instance again.
        if not self._state.adding or self.pk is not None:
            raise ValidationError("Use guarded outbox edit/retry services for existing jobs.")
        return super().save(*args, **kwargs)
    def __str__(self):
        return f"{self.kind} — {self.get_state_display()}"

class RateBucket(models.Model):
    key = models.CharField(max_length=64,unique=True)
    count = models.PositiveIntegerField(default=0)
    started_at = models.DateTimeField(default=timezone.now)


class NomineeResponse(models.Model):
    nomination = models.OneToOneField(Nomination,on_delete=models.CASCADE,related_name="response")
    answers = models.JSONField(default=dict)
    category_answers = models.JSONField(default=list)
    beneficiary_quote = models.TextField(blank=True)
    quote_permission = models.BooleanField(default=False)
    age = models.PositiveIntegerField(null=True,blank=True)
    partner_contacts = models.TextField(blank=True)
    evidence_links = models.JSONField(default=list)
    contact_permission = models.BooleanField(default=False)
    accuracy_consent = models.BooleanField(default=False)
    publication_consent = models.BooleanField(default=False)
    completed_at = models.DateTimeField(null=True,blank=True)
    submission_version = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)
    def __str__(self):
        return f"Response #{self.nomination_id}"


def private_upload(instance,filename):
    import uuid
    from pathlib import Path
    return f"entries/{instance.nomination_id}/{uuid.uuid4().hex}{Path(filename).suffix.lower()}"

class Evidence(models.Model):
    nomination = models.ForeignKey(Nomination,on_delete=models.CASCADE,related_name="evidence")
    kind = models.CharField(max_length=10,choices=[("evidence","Evidence"),("photo","Optional photo")],default="evidence")
    file = models.FileField(upload_to=private_upload)
    original_name = models.CharField(max_length=180)
    content_type = models.CharField(max_length=80)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    def __str__(self):
        return self.original_name

class JudgeAssignment(models.Model):
    judge = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.CASCADE)
    category = models.ForeignKey(Category,on_delete=models.CASCADE)
    class Meta:
        constraints=[models.UniqueConstraint(fields=["judge","category"],name="unique_judge_category")]
    def __str__(self):
        return f"{self.judge} — {self.category}"

class ConflictFlag(models.Model):
    judge = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.CASCADE)
    nomination = models.ForeignKey(Nomination,on_delete=models.CASCADE)
    note = models.TextField(blank=True,max_length=1000)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=["judge","nomination"],name="unique_judge_conflict")]
    def __str__(self):
        return f"Conflict #{self.nomination_id} — {self.judge}"

class FestivalInterest(models.Model):
    edition = models.ForeignKey(Edition,on_delete=models.PROTECT)
    group_name = models.CharField(max_length=180)
    contact_name = models.CharField(max_length=180)
    email = models.EmailField()
    contributions = models.JSONField(default=list)
    notes = models.TextField(blank=True)
    consent = models.BooleanField(default=False)
    fingerprint = models.CharField(max_length=64,unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    def __str__(self):
        return self.group_name

class Result(models.Model):
    archived_public = models.BooleanField(default=False,editable=False)
    nomination = models.ForeignKey(Nomination,on_delete=models.CASCADE)
    edition = models.ForeignKey(Edition,on_delete=models.PROTECT)
    category = models.ForeignKey(Category,on_delete=models.PROTECT)
    kind = models.CharField(max_length=10,choices=[("finalist","Finalist"),("winner","Winner")])
    name = models.CharField(max_length=180,help_text="Approved public display name")
    summary = models.TextField(blank=True)
    quote = models.TextField(blank=True)
    approved = models.BooleanField(default=False)
    class Meta:
        constraints=[models.UniqueConstraint(fields=["nomination","kind"],name="one_result_stage_per_nomination")]
        ordering=["category__position","name"]
    def clean(self):
        if self.nomination_id:
            entry=Nomination.objects.filter(pk=self.nomination_id).first()
            if not entry:
                raise ValidationError({"nomination":"Choose a current nomination."})
            if self.edition_id!=entry.edition_id or self.category_id!=entry.category_id:
                raise ValidationError("Result edition/category must match the nomination.")
            response=NomineeResponse.objects.filter(nomination_id=entry.pk).first()
            completed_status=entry.status in {Nomination.Status.COMPLETE,Nomination.Status.SHORTLISTED,Nomination.Status.FINALIST,Nomination.Status.WINNER}
            if self.approved and (entry.anonymised_at or not completed_status or not response or response.completed_at is None or not response.publication_consent):
                raise ValidationError("Approval requires a completed response and separate publication consent.")
            if self.quote and (not response or not response.quote_permission or self.quote!=response.beneficiary_quote):
                raise ValidationError({"quote":"Only use the permission-cleared beneficiary quote from the response."})
    @property
    def display_name(self):
        return self.name
    @property
    def result_type(self):
        return self.kind
    def __str__(self):
        return f"{self.name} — {self.get_kind_display()}"
