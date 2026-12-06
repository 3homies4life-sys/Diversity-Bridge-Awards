import hashlib, json, secrets
from datetime import timedelta
from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.urls import reverse
from django.utils.crypto import salted_hmac
from .models import Edition, Nomination, Outbox, EmailTemplate, SiteContent, RateBucket
from .mailing import DEFAULT_EMAILS
CORE_ANSWERS = ("what_changed","who_benefited","how_known","will_last")
NOMINATION_ANSWERS = CORE_ANSWERS[:3]
# Explicit identity scrub list: extend this when adding identity-bearing fields.
NOMINATION_ANONYMISATION = {
    "nominee_name":"[Deleted]", "nominator_name":"[Deleted]",
    "nominee_email":"", "nominator_email":"", "nomination_answers":{},
    "nominee_organisation":"", "nominator_relationship":"",
    "token_digest":None, "name_permission":False, "consent":False,
    "self_nomination":False, "status":"declined",
}

def rate_allowed(request,scope,limit=None):
    key = salted_hmac("rate",scope+":"+request.META.get("REMOTE_ADDR","unknown")).hexdigest()
    with transaction.atomic():
        bucket,_ = RateBucket.objects.get_or_create(key=key)
        if bucket.started_at < timezone.now()-timedelta(hours=1):
            RateBucket.objects.filter(pk=bucket.pk).update(count=0,started_at=timezone.now())
        RateBucket.objects.filter(pk=bucket.pk).update(count=F("count")+1)
        bucket.refresh_from_db()
    return bucket.count <= (limit or settings.PUBLIC_RATE_LIMIT)

@transaction.atomic
def queue(kind,recipient,dedupe,context,nomination=None,festival_interest=None):
    if kind.startswith("organiser_"):
        edition=nomination.edition if nomination else festival_interest.edition if festival_interest else None
        if edition:
            recipient=edition.alert_recipients.get(kind,"bridgebuilders@diversitybridge.org.uk")
    if not recipient:
        return None
    if nomination:
        nomination=Nomination.objects.select_for_update().filter(pk=nomination.pk,anonymised_at__isnull=True).first()
        if nomination is None:
            return None
    subject,body = DEFAULT_EMAILS[kind]
    EmailTemplate.objects.get_or_create(key=kind,defaults={"subject":subject,"body":body})
    job,_ = Outbox.objects.get_or_create(dedupe_key=dedupe,defaults={"kind":kind,"recipient":recipient,"context":context,"nomination":nomination,"festival_interest":festival_interest})
    return job


def _locked_outbox(pk):
    """Lock parent before job, matching deletion/mutation order on row-locking DBs."""
    from .models import FestivalInterest
    from .admin_edits import _fence_existing
    identity=Outbox.objects.filter(pk=pk).values("nomination_id","festival_interest_id").first()
    if not identity:
        return None
    if identity["nomination_id"]:
        parent=_fence_existing(Nomination,identity["nomination_id"])
        if not parent or parent.anonymised_at:
            return None
    if identity["festival_interest_id"] and not _fence_existing(FestivalInterest,identity["festival_interest_id"]):
        return None
    return _fence_existing(Outbox,pk,identity=identity)


@transaction.atomic
def edit_outbox(pk,changes):
    from django.core.exceptions import ValidationError
    allowed={"recipient","custom_subject","custom_body"}
    if set(changes)-allowed:
        raise ValidationError("Only recipient and message overrides may be edited.")
    if "\r" in changes.get("custom_subject","") or "\n" in changes.get("custom_subject",""):
        raise ValidationError("Subject must be one line.")
    job=_locked_outbox(pk)
    if not job or job.state not in {"queued","failed"}:
        return False
    return bool(Outbox.objects.filter(pk=pk,state=job.state).update(**changes))


@transaction.atomic
def retry_outbox(pk):
    job=_locked_outbox(pk)
    if not job or job.state!="failed":
        return False
    return bool(Outbox.objects.filter(pk=pk,state="failed").update(state="queued",attempts=0,next_attempt_at=timezone.now(),last_error=""))

def mail_context(entry,token=""):
    site = SiteContent.objects.first()
    from .mailing import PENDING_JUDGING_TIMING,PENDING_FESTIVAL_SHOWCASE
    judging_timing = entry.edition.judging_timing.strip() or PENDING_JUDGING_TIMING
    showcase = entry.edition.festival_showcase_details.strip() or PENDING_FESTIVAL_SHOWCASE
    return {"festival_showcase_details":showcase,"judging_timing":judging_timing,"site_name":site.brand_name if site else "Diversity Bridge Awards", "reference":str(entry.pk),"nominee_name":entry.nominee_name,"category":entry.category.name,"private_url":settings.PUBLIC_BASE_URL.rstrip("/")+reverse("nominee",args=[token]) if token else "", "deadline":entry.edition.response_deadline.isoformat() if entry.edition.response_deadline else "Local preview only; live deadline not yet agreed", "nominator_attribution":f"Nominated by {entry.nominator_name}." if entry.name_permission else "The nominator has not given permission to share their name."}

@transaction.atomic
def create_nomination(data,edition):
    from django.core.exceptions import ValidationError
    from .forms import NominationForm
    edition=Edition.objects.select_for_update().get(pk=edition.pk)
    if data.get("photo") or data.get("evidence_files"):
        raise ValidationError("No file uploads are accepted. Use evidence links instead.")
    payload={**data,"category":getattr(data.get("category"),"pk",data.get("category"))}
    checked=NominationForm(payload,edition=edition)
    if not checked.is_valid():
        raise ValidationError(checked.errors.as_json())
    data=checked.cleaned_data
    serial = {k:(v.pk if k=="category" else v) for k,v in data.items() if k!="website"}
    digest = hashlib.sha256((str(edition.pk)+json.dumps(serial,sort_keys=True)).encode()).hexdigest()
    existing = Nomination.objects.filter(fingerprint=digest).first()
    if existing:
        return existing,False
    token = secrets.token_urlsafe(32)
    expiry = edition.response_deadline or timezone.now()+timedelta(days=settings.RESPONSE_TOKEN_DAYS)
    entry = Nomination.objects.create(edition=edition,category=data["category"],nominee_name=data["nominee_name"],nominee_email=data["nominee_email"].lower(),nominee_organisation=data.get("nominee_organisation",""),nominator_relationship=data.get("nominator_relationship",""),nominator_name=data["nominator_name"],nominator_email=data["nominator_email"].lower(),nomination_answers={k:data[k] for k in NOMINATION_ANSWERS},question_snapshot=data["category"].judging_questions,question_limits_snapshot=list(data["category"].question_word_limits),self_nomination=data["self_nomination"],name_permission=data["name_permission"],consent=data["consent"],fingerprint=digest,token_digest=hashlib.sha256(token.encode()).hexdigest(),token_expires_at=expiry)
    context = mail_context(entry,token)
    queue("nominator_receipt",entry.nominator_email,f"nomination:{entry.pk}:receipt",{k:v for k,v in context.items() if k!="private_url"},entry)
    queue("nominee_invitation",entry.nominee_email,f"nomination:{entry.pk}:invite",context,entry)
    queue("organiser_nomination",settings.ORGANISER_EMAIL,f"nomination:{entry.pk}:organiser",{"reference":str(entry.pk)},entry)
    return entry,True


def entry_for_token(token):
    from django.http import Http404
    if len(token)!=43:
        raise Http404("Private link not available")
    digest=hashlib.sha256(token.encode()).hexdigest()
    entry=Nomination.objects.select_related("category","edition").filter(token_digest=digest,anonymised_at__isnull=True).first()
    _validate_capability(entry,token)
    return entry


def _validate_capability(entry,token):
    from django.http import Http404
    if not entry or not isinstance(token,str) or len(token)!=43 or entry.anonymised_at or entry.status==Nomination.Status.DECLINED or not entry.token_digest or not secrets.compare_digest(entry.token_digest,hashlib.sha256(token.encode()).hexdigest()):
        raise Http404("Private link not available")
    deadline=entry.edition.response_deadline
    if entry.token_expires_at<=timezone.now() or (deadline and deadline<=timezone.now()) or (not settings.DEBUG and not deadline):
        raise Http404("Private link has expired; contact the organisers")


def _locked_nomination(pk):
    # A no-op UPDATE is a write fence on SQLite; row locks alone do nothing there.
    Nomination.objects.filter(pk=pk).update(updated_at=F("updated_at"))
    entry=Nomination.objects.select_for_update().filter(pk=pk).first()
    if entry:
        entry.edition=Edition.objects.select_for_update().get(pk=entry.edition_id)
    return entry


def save_response(entry,data,final=False,*,token):
    from .uploads import private_upload_batch
    with private_upload_batch() as store:
        with transaction.atomic():
            return _save_response(entry,data,final,store,token)


def _save_response(entry,data,final,store,token):
    from .models import NomineeResponse
    # Recheck inside the transaction so completion cannot be downgraded by a stale draft.
    entry=_locked_nomination(entry.pk)
    _validate_capability(entry,token)
    if entry.is_complete:
        return
    from django.core.exceptions import ValidationError
    from .models import Evidence
    removed=data.get("remove_evidence")
    removed_ids=list(removed.values_list("pk",flat=True)) if removed is not None else []
    retained=Evidence.objects.filter(nomination=entry,kind="evidence").exclude(pk__in=removed_ids).count()
    uploads=data.get("evidence_files",[])
    if len(data.get("evidence_links",[]))>5:
        raise ValidationError("Use up to five evidence links.")
    if uploads or data.get("photo"):
        raise ValidationError("No file uploads are accepted. Use evidence links instead.")
    # Revalidate fresh, stored limits and final requirements under the write fence.
    # HTTP validation alone is not authoritative when settings change between requests.
    from .forms import ResponseForm
    payload=dict(data)
    payload["evidence_links"]="\n".join(data.get("evidence_links",[]))
    payload["remove_evidence"]=removed_ids
    checked=ResponseForm(payload,entry=entry,final=final)
    if not checked.is_valid():
        raise ValidationError(checked.errors.as_json())
    data=checked.cleaned_data
    response,_=NomineeResponse.objects.get_or_create(nomination=entry)
    response.answers={key:data.get(key,"") for key in CORE_ANSWERS}
    response.category_answers=[data.get(f"category_{i}","") for i in range(len(entry.question_snapshot))]
    for name in ("beneficiary_quote","quote_permission","evidence_links","contact_permission","accuracy_consent","publication_consent"):
        setattr(response,name,data.get(name))
    response.age=data.get("age")
    response.partner_contacts=data.get("partner_contacts","")
    if final:
        response.completed_at=timezone.now()
        response.submission_version+=1
        entry.status=Nomination.Status.COMPLETE
        entry.save(update_fields=["status","updated_at"])
    response.save()
    from .uploads import delete_private_evidence
    if removed_ids:
        delete_private_evidence(Evidence.objects.filter(nomination=entry,pk__in=removed_ids))
    for upload in uploads:
        store(entry,upload)
    if data.get("photo"):
        delete_private_evidence(Evidence.objects.filter(nomination=entry,kind="photo"))
        upload=data["photo"]
        store(entry,upload,kind="photo")
    if final:
        context=mail_context(entry)
        Outbox.objects.filter(nomination=entry,kind="reminder",state__in=["queued","failed"]).delete()
        queue("response_receipt",entry.nominee_email,f"nomination:{entry.pk}:complete:{response.submission_version}",context,entry)
        queue("organiser_complete",settings.ORGANISER_EMAIL,f"nomination:{entry.pk}:complete-organiser:{response.submission_version}",{"reference":str(entry.pk)},entry)

@transaction.atomic
def decline_entry(entry,*,token):
    entry=_locked_nomination(entry.pk)
    _validate_capability(entry,token)
    entry.status=Nomination.Status.DECLINED
    entry.token_digest=None
    entry.save(update_fields=["status","token_digest","updated_at"])
    # Invitations/reminders must not continue after a withdrawal.
    Outbox.objects.filter(nomination=entry,state__in=["queued","failed"],kind__in=["nominee_invitation","reminder","finalist_news"]).delete()
    queue("decline_note",entry.nominator_email,f"nomination:{entry.pk}:decline",mail_context(entry),entry)
    queue("organiser_decline",settings.ORGANISER_EMAIL,f"nomination:{entry.pk}:decline-organiser",{"reference":str(entry.pk)},entry)


@transaction.atomic
def create_festival_interest(data,edition):
    from .models import FestivalInterest
    digest=hashlib.sha256((str(edition.pk)+json.dumps(data,sort_keys=True)).encode()).hexdigest()
    clean={k:v for k,v in data.items() if k!="website"}
    interest,created=FestivalInterest.objects.get_or_create(fingerprint=digest,defaults={"edition":edition,**clean})
    if created:
        for kind,recipient in [("festival_receipt",interest.email),("organiser_festival",settings.ORGANISER_EMAIL)]:
            queue(kind,recipient,f"festival:{interest.pk}:{kind}",{"group_name":interest.group_name,"reference":str(interest.pk),"site_name":"Diversity Bridge Awards"},festival_interest=interest)
    return interest

def organiser(user):
    return user.is_authenticated and user.is_active and (user.is_superuser or (user.is_staff and user.has_perm("awards.change_nomination")))

def judge_entries(user):
    return Nomination.objects.exclude(conflictflag__judge=user).filter(category__judgeassignment__judge=user,response__completed_at__isnull=False,status__in=["complete","shortlisted","finalist","winner"],anonymised_at__isnull=True).select_related("category","response").distinct()

@transaction.atomic
def save_judge_conflict(nomination_id,judge_id,note):
    """Authorise and write under the same parent-first fence as erasure/reopen.

    Accept IDs, not an eligible entry cached by an earlier HTTP lookup. The
    parent UPDATE also serialises writers on SQLite; lock errors fail closed.
    Child locks retain completion and assignment until the conflict commits.
    """
    from django.http import Http404
    from .models import NomineeResponse,JudgeAssignment,ConflictFlag
    entry=_locked_nomination(nomination_id)
    if not entry or entry.anonymised_at or entry.status not in {"complete","shortlisted","finalist","winner"}:
        raise Http404("Entry not available")
    response=NomineeResponse.objects.select_for_update().filter(nomination_id=entry.pk).first()
    if not response or response.completed_at is None:
        raise Http404("Entry not available")
    assignment=JudgeAssignment.objects.select_for_update().filter(judge_id=judge_id,category_id=entry.category_id).first()
    if not assignment:
        raise Http404("Entry not available")
    return ConflictFlag.objects.update_or_create(judge_id=judge_id,nomination_id=entry.pk,defaults={"note":note})


def public_results(edition):
    from .models import Result
    if not edition or edition.results_stage=="pending":
        return Result.objects.none()
    from django.db.models import Q
    qs=Result.objects.filter(edition=edition,approved=True).filter(Q(archived_public=True,nomination__anonymised_at__isnull=False) | Q(archived_public=False,nomination__anonymised_at__isnull=True,nomination__response__publication_consent=True,nomination__response__completed_at__isnull=False,nomination__status__in=["complete","shortlisted","finalist","winner"]))
    if edition.results_stage=="finalists":
        qs=qs.filter(kind="finalist")
    return qs.select_related("category","nomination")


def _job_current(job):
    """Validate lifecycle-sensitive jobs from current rows, never relation caches."""
    if job.kind == "overdue_note":
        entry=_locked_nomination(job.nomination_id) if job.nomination_id else None
        return bool(entry and not entry.anonymised_at and entry.status in {"nominated","emailed"} and not entry.is_complete and entry.edition.reminders_confirmed and entry.edition.response_deadline and timezone.now()>=entry.edition.response_deadline and job.context.get("deadline")==entry.edition.response_deadline.isoformat())
    if job.kind not in {"nominee_invitation","reminder","finalist_news"}:
        return True
    entry=_locked_nomination(job.nomination_id) if job.nomination_id else None
    if not entry or entry.anonymised_at or entry.status=="declined":
        return False
    if job.kind=="finalist_news":
        return entry.status in {"finalist","winner"} and entry.is_complete
    import re
    from urllib.parse import urlsplit
    from django.http import Http404
    match=re.fullmatch(r"/nominee/([A-Za-z0-9_-]{43})/",urlsplit(job.context.get("private_url","")).path)
    if not match:
        return False
    try:
        _validate_capability(entry,match.group(1))
    except Http404:
        return False
    if job.kind=="reminder":
        now=timezone.now()
        deadline=entry.edition.response_deadline
        return bool(entry.status in {"nominated","emailed"} and not getattr(getattr(entry,"response",None),"completed_at",None)
            and deadline and deadline>now and entry.edition.reminders_confirmed
            and job.context.get("reminder_offset") in entry.edition.reminder_offsets
            and now>=deadline-timedelta(days=job.context["reminder_offset"])
            and job.context.get("deadline")==deadline.isoformat())
    return True


def process_outbox(limit=100):
    """Process due jobs once. Capture is explicitly not delivery. SMTP is server acceptance."""
    from pathlib import Path
    from django.core.mail import EmailMessage,get_connection
    from .mailing import render_email
    processed=0
    ids=list(Outbox.objects.filter(state__in=["queued","failed"],attempts__lt=5,next_attempt_at__lte=timezone.now()).order_by("created_at").values_list("pk",flat=True)[:limit])
    for pk in ids:
        capture_file=None
        # Keep the database lease and private-data deletion mutually exclusive.
        try:
            with transaction.atomic():
                job=_locked_outbox(pk)
                if not job or job.state not in {"queued","failed"} or job.attempts>=5 or job.next_attempt_at>timezone.now():
                    continue
                if not Outbox.objects.filter(pk=pk,state=job.state,attempts=job.attempts).update(state="processing",attempts=F("attempts")+1):
                    continue
                job.state="processing"
                job.attempts+=1
                try:
                    if job.nomination_id and job.nomination.anonymised_at:
                        job.delete()
                        continue
                    template=EmailTemplate.objects.get(key=job.kind,active=True)
                    subject,body=render_email(template,job.context)
                    subject=job.custom_subject or subject
                    body=job.custom_body or body
                    if not _job_current(job):
                        job.delete()
                        continue
                    if "\r" in subject or "\n" in subject:
                        raise ValueError("Email subject must be one line")
                    edition=job.nomination.edition if job.nomination_id else job.festival_interest.edition if job.festival_interest_id else None
                    reply_to=edition.reply_to_email if edition else "bridgebuilders@diversitybridge.org.uk"
                    message=EmailMessage(subject,body,settings.DEFAULT_FROM_EMAIL,[job.recipient],reply_to=[reply_to],headers={"Message-ID":f"<awards-outbox-{job.pk}@diversity-bridge.local>"})
                    if settings.EMAIL_TRANSPORT=="capture":
                        directory=settings.VAR_DIR/"captures"
                        directory.mkdir(parents=True,exist_ok=True)
                        filename=f"outbox-{job.pk}.eml"
                        # Stable path means a retry cannot create a duplicate capture.
                        capture_file=directory/filename
                        capture_file.write_bytes(message.message().as_bytes())
                        job.capture_path=filename
                        job.state="captured"
                    elif settings.EMAIL_TRANSPORT=="smtp":
                        if not settings.EMAIL_HOST or (not settings.DEBUG and (not settings.EMAIL_USE_TLS and not getattr(settings,"EMAIL_USE_SSL",False))):
                            raise ValueError("SMTP needs a configured host and production encryption")
                        if not settings.DEBUG and (settings.DEFAULT_FROM_EMAIL.endswith("@localhost") or not settings.ORGANISER_EMAIL):
                            raise ValueError("Production sender and organiser address required")
                        message.connection=get_connection("django.core.mail.backends.smtp.EmailBackend")
                        if message.send(fail_silently=False)!=1:
                            raise ValueError("SMTP did not accept this message")
                        job.state="sent"
                    else:
                        raise ValueError("Choose capture or smtp transport")
                    job.last_error=""
                    job.processed_at=timezone.now()
                    if not Outbox.objects.filter(pk=pk,state="processing").update(state=job.state,capture_path=job.capture_path,last_error="",processed_at=job.processed_at):
                        if capture_file:
                            capture_file.unlink(missing_ok=True)
                        continue
                    if job.kind=="nominee_invitation" and job.state=="sent" and job.nomination_id:
                        Nomination.objects.filter(pk=job.nomination_id,status="nominated",anonymised_at__isnull=True).update(status="emailed")
                    processed+=1
                except Exception as exc:
                    if capture_file:
                        capture_file.unlink(missing_ok=True)
                    # Store exception class only: network errors can contain credentials or private payloads.
                    job.state="failed"
                    job.last_error=f"{type(exc).__name__}: check transport configuration or template; no delivery confirmed."
                    job.next_attempt_at=timezone.now()+timedelta(minutes=min(60,2**job.attempts))
                    Outbox.objects.filter(pk=pk,state="processing").update(state="failed",last_error=job.last_error,next_attempt_at=job.next_attempt_at)
        except BaseException:
            # Includes transaction finalisation errors and interrupted writes.
            if capture_file:
                capture_file.unlink(missing_ok=True)
            raise
    return processed


def delete_capture_files(pk,capture_path=""):
    """Delete the deterministic ID path even if its DB finalisation rolled back."""
    base=(settings.VAR_DIR/"captures").resolve()
    for name in {f"outbox-{int(pk)}.eml",capture_path} - {""}:
        path=(base/name).resolve()
        if path.is_relative_to(base) and path!=base:
            path.unlink(missing_ok=True)


def reconcile_private_captures(min_age_seconds=3600):
    """Reap aged rollback/crash captures under the same live-job lock as workers.

    The grace protects recent files; zero age is only for quiescent maintenance.
    A later rollback has no Django hook, so this reconciliation is mandatory.
    """
    import re,time
    if min_age_seconds<0:
        raise ValueError("Minimum age cannot be negative")
    directory=settings.VAR_DIR/"captures"
    if not directory.exists():
        return 0
    removed=0
    cutoff=time.time()-min_age_seconds
    for path in directory.iterdir():
        match=re.fullmatch(r"outbox-([1-9][0-9]*)\.eml",path.name)
        if not match or path.is_symlink() or not path.is_file():
            continue
        pk=int(match.group(1))
        with transaction.atomic():
            job=_locked_outbox(pk)
            # A real write fence on SQLite; row locks are ignored there.
            Outbox.objects.filter(pk=pk).update(attempts=F("attempts"))
            if job and job.state=="captured" and job.capture_path==path.name:
                continue
            if path.exists() and path.stat().st_mtime<=cutoff:
                path.unlink()
                removed+=1
    return removed

@transaction.atomic
def schedule_reminders():
    created=0
    now=timezone.now()
    for edition in Edition.objects.filter(reminders_confirmed=True,response_deadline__isnull=False):
        deadline=edition.response_deadline
        for candidate in Nomination.objects.filter(edition=edition,status__in=["nominated","emailed"],anonymised_at__isnull=True):
            entry=_locked_nomination(candidate.pk)
            if not entry or entry.anonymised_at or entry.status not in {"nominated","emailed"} or entry.is_complete:
                continue
            if now>=deadline:
                key=f"nomination:{entry.pk}:overdue:{deadline.isoformat()}"
                if not Outbox.objects.filter(dedupe_key=key).exists():
                    queue("overdue_note",entry.nominator_email,key,{"nominee_name":entry.nominee_name,"site_name":"The Diversity Bridge Awards","deadline":deadline.isoformat()},entry)
                    created+=1
                continue
            if entry.token_expires_at<=now:
                continue
            invite=Outbox.objects.filter(nomination=entry,kind="nominee_invitation").order_by("-created_at").first()
            if not invite or not invite.context.get("private_url"):
                continue
            for offset in sorted(set(edition.reminder_offsets),reverse=True):
                if now<deadline-timedelta(days=offset):
                    continue
                key=f"nomination:{entry.pk}:reminder:{deadline.isoformat()}:{offset}"
                if Outbox.objects.filter(dedupe_key=key).exists():
                    continue
                context=mail_context(entry)
                context.update(private_url=invite.context["private_url"],reminder_offset=offset)
                queue("reminder",entry.nominee_email,key,context,entry)
                created+=1
    return created

@transaction.atomic
def transition_status(entry,status):
    from django.core.exceptions import ValidationError
    entry=_locked_nomination(entry.pk)
    if entry.anonymised_at:
        raise ValidationError("Deleted entries cannot change status.")
    if status==entry.status:
        return entry
    transitions={"complete":{"shortlisted"},"shortlisted":{"complete","finalist"},"finalist":{"shortlisted","winner"},"winner":{"finalist"}}
    if not entry.is_complete or status not in transitions.get(entry.status,set()):
        raise ValidationError("Only completed entries can advance: Form complete → Shortlisted → Finalist → Winner. Safe backward review is allowed. Email status is set only by SMTP.")
    entry.status=status
    entry.save(update_fields=["status","updated_at"])
    if status not in {"finalist","winner"}:
        Outbox.objects.filter(nomination=entry,kind="finalist_news",state__in=["queued","failed"]).delete()
    if status=="finalist":
        queue("finalist_news",entry.nominee_email,f"nomination:{entry.pk}:finalist",mail_context(entry),entry)
    return entry

@transaction.atomic
def anonymise_nomination(entry,*,preserve_public_archive=False):
    from .models import NomineeResponse,Result,ConflictFlag,Evidence
    Nomination.objects.filter(pk=entry.pk).update(updated_at=F("updated_at"))
    entry=Nomination.objects.select_for_update().get(pk=entry.pk)
    from .uploads import delete_private_evidence,purge_nomination_directory
    delete_private_evidence(Evidence.objects.filter(nomination=entry))
    transaction.on_commit(lambda:purge_nomination_directory(entry.pk),robust=True)
    Outbox.objects.filter(nomination=entry).delete()
    results=Result.objects.filter(nomination=entry)
    from .signals import purge_private_admin_logs
    for result in results:
        purge_private_admin_logs(result)
    if preserve_public_archive:
        eligible=entry.status in {"shortlisted","finalist","winner"} and NomineeResponse.objects.filter(nomination=entry,completed_at__isnull=False,publication_consent=True).exists()
        if eligible:
            # Only already approved public fields survive; never derive copy from private answers.
            results.filter(approved=True).update(archived_public=True)
        results.filter(archived_public=False).delete()
    else:
        results.delete()
    ConflictFlag.objects.filter(nomination=entry).delete()
    NomineeResponse.objects.filter(nomination=entry).delete()
    from .signals import purge_private_admin_logs
    purge_private_admin_logs(entry)
    Nomination.objects.filter(pk=entry.pk).update(**NOMINATION_ANONYMISATION,
        fingerprint=hashlib.sha256(secrets.token_bytes(32)).hexdigest(),
        anonymised_at=timezone.now(),updated_at=timezone.now())

def six_months_after(day):
    import calendar
    month=day.month+6
    year=day.year+(month-1)//12
    month=(month-1)%12+1
    return day.replace(year=year,month=month,day=min(day.day,calendar.monthrange(year,month)[1]))

def _retention_due(edition,now):
    return bool(edition.retention_policy_confirmed and edition.awards_night_date and timezone.localdate(now)>=six_months_after(edition.awards_night_date))

def apply_retention():
    """Opt-in only; each purge uses parent-before-edition lock order, as intake does."""
    from .models import FestivalInterest
    from .admin_edits import _fence_existing
    count=0
    now=timezone.now()
    for edition in Edition.objects.filter(retention_policy_confirmed=True,awards_night_date__isnull=False):
        if not _retention_due(edition,now):
            continue
        for pk in Nomination.objects.filter(edition=edition,anonymised_at__isnull=True).values_list("pk",flat=True):
            with transaction.atomic():
                entry=_locked_nomination(pk)
                if not entry or entry.anonymised_at or not _retention_due(entry.edition,now):
                    continue
                anonymise_nomination(entry,preserve_public_archive=True)
                count+=1
        for pk in FestivalInterest.objects.filter(edition=edition).values_list("pk",flat=True):
            with transaction.atomic():
                interest=_fence_existing(FestivalInterest,pk)
                if not interest:
                    continue
                current=Edition.objects.select_for_update().get(pk=interest.edition_id)
                if not _retention_due(current,now):
                    continue
                interest.delete()
                count+=1
    RateBucket.objects.filter(started_at__lt=now-timedelta(hours=2)).delete()
    return count

@transaction.atomic
def renew_private_link(entry,reopen=False):
    from .models import Result
    from django.core.exceptions import ValidationError
    entry=_locked_nomination(entry.pk)
    if entry.anonymised_at or entry.status=="declined":
        raise ValidationError("Deleted or declined entries cannot be renewed.")
    deadline=entry.edition.response_deadline
    if not settings.DEBUG and (not deadline or deadline<=timezone.now()):
        raise ValidationError("Set an approved future response deadline first.")
    if reopen and hasattr(entry,"response"):
        response=entry.response
        response.completed_at=None
        response.publication_consent=False
        response.save(update_fields=["completed_at","publication_consent"])
        Result.objects.filter(nomination=entry).update(approved=False)
        Outbox.objects.filter(nomination=entry,kind="finalist_news",state__in=["queued","failed"]).delete()
        entry.status="nominated"
    token=secrets.token_urlsafe(32)
    entry.token_digest=hashlib.sha256(token.encode()).hexdigest()
    entry.token_expires_at=deadline or timezone.now()+timedelta(days=settings.RESPONSE_TOKEN_DAYS)
    entry.save(update_fields=["status","token_digest","token_expires_at","updated_at"])
    Outbox.objects.filter(nomination=entry,kind__in=["nominee_invitation","reminder"],state__in=["queued","failed"]).delete()
    queue("nominee_invitation",entry.nominee_email,f"nomination:{entry.pk}:renew:{entry.token_digest[:16]}",mail_context(entry,token),entry)
    return entry
