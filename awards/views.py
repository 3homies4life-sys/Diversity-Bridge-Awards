from django.shortcuts import render, redirect
from django.conf import settings
from django.utils import timezone
from django.http import HttpResponse
from .services import create_nomination, rate_allowed
from .errors import recovery_response
from .forms import NominationForm, ResponseForm
from .services import entry_for_token, save_response, decline_entry
from django.contrib import messages
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from .models import Edition, Category

def nominate(request):
    edition = Edition.objects.filter(is_current=True).first()
    category = Category.objects.filter(edition=edition,slug=request.GET.get("category","")).first()
    accepting = bool(edition and edition.accepts_nominations())
    if request.method == "POST" and not accepting:
        return recovery_response(403, template="recovery_status.html", detail="Nominations are closed until an approved window is configured.")
    if request.method == "POST" and not rate_allowed(request,"nominate"):
        return recovery_response(429, template="recovery_status.html", detail="Too many attempts. Please try again in an hour.")
    form = NominationForm(request.POST if request.method=="POST" else None,request.FILES if request.method=="POST" else None,edition=edition,initial={"category":category})
    if request.method == "POST" and form.is_valid():
        create_nomination(form.cleaned_data,edition)
        return redirect("nomination_thanks")
    return render(request,"forms/nominate.html",{"form":form,"accepting":bool(edition and edition.accepts_nominations())})


def nomination_thanks(request):
    return render(request,"forms/thanks.html",{"heading":"Nomination saved", "detail":"Your nomination is stored. The receipt and invitation are queued. In local preview emails are captured locally, not sent. No invitation delivery is claimed."})

@never_cache
@require_http_methods(["GET","POST"])
def nominee(request,token):
    entry=entry_for_token(token)
    if request.method=="POST" and not rate_allowed(request,"nominee",60):
        return recovery_response(429, template="recovery_status.html", detail="Too many attempts. Please try again in an hour.")
    action=request.POST.get("action","")
    if request.method=="POST" and action=="decline":
        if request.POST.get("confirm_decline")=="on":
            decline_entry(entry,token=token)
            return redirect("declined_thanks")
        messages.error(request,"Tick the confirmation box to decline.")
    response=getattr(entry,"response",None)
    initial={}
    if response:
        initial={**response.answers,**{f"category_{i}":a for i,a in enumerate(response.category_answers)}, "evidence_links":"\n".join(response.evidence_links)}
        for field in ("beneficiary_quote","quote_permission","age","partner_contacts","contact_permission","accuracy_consent","publication_consent"):
            initial[field]=getattr(response,field)
    bound=request.method=="POST" and action in {"draft","complete"} and not entry.is_complete
    form=ResponseForm(request.POST if bound else None,request.FILES if bound else None,entry=entry,final=action=="complete",initial=initial)
    if bound and form.is_valid():
        try:
            save_response(entry,form.cleaned_data,final=action=="complete",token=token)
        except ValidationError as exc:
            form.add_error(None,exc)
        else:
            messages.success(request,"Response completed and receipt queued." if action=="complete" else "Draft saved. Return using this same private link.")
            return redirect("nominee",token=token)
    result=render(request,"forms/nominee.html",{"form":form,"nomination":entry,"complete":entry.is_complete,"token":token})
    result["Referrer-Policy"]="same-origin"
    return result

def declined_thanks(request):
    return render(request,"forms/thanks.html",{"heading":"Your decision is saved","detail":"You have declined this nomination. Your private link has been revoked. A polite update is queued for the nominator; no reason is shared."})


import csv
from io import StringIO
from functools import wraps
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView,LogoutView
from django.core.exceptions import PermissionDenied
from django.http import Http404,FileResponse
from django.shortcuts import get_object_or_404
from .models import Nomination,Evidence,ConflictFlag,Outbox,Result,Sponsor,Supporter
from .forms import FestivalInterestForm
from .services import organiser,judge_entries,create_festival_interest

def organiser_required(view):
    @login_required
    @wraps(view)
    def protected(request,*args,**kwargs):
        if not organiser(request.user):
            raise PermissionDenied
        return view(request,*args,**kwargs)
    return protected

class StaffLoginView(LoginView):
    template_name="operations/login.html"
    def post(self,request,*args,**kwargs):
        if not rate_allowed(request,"login",10):
            return recovery_response(429, template="recovery_status.html", detail="Too many login attempts. Try again in an hour.")
        return super().post(request,*args,**kwargs)

def public_page(request,page):
    return render(request,f"public/{page}.html")

def results(request):
    if request.GET.get("edition"):
        get_object_or_404(Edition,slug=request.GET["edition"])
    return render(request,"public/results.html")

@require_http_methods(["GET","POST"])
def festival(request):
    edition=Edition.objects.filter(is_current=True).first()
    form=FestivalInterestForm(request.POST if request.method=="POST" else None)
    if request.method=="POST":
        if not edition:
            return recovery_response(403, template="recovery_status.html", detail="Festival registration is not configured.")
        if not rate_allowed(request,"festival"):
            return recovery_response(429, template="recovery_status.html", detail="Too many attempts. Please try again in an hour.")
        if form.is_valid():
            create_festival_interest(form.cleaned_data,edition)
            messages.success(request,"Festival interest saved. Receipt and team notification queued. Local preview messages are captured, not sent; this is not a confirmed programme place.")
            return redirect("festival")
    return render(request,"public/festival.html",{"form":form,"festival_form":form})

@never_cache
@login_required
def judge_dashboard(request):
    return render(request,"operations/judge_dashboard.html",{"entries":judge_entries(request.user)})

@never_cache
@login_required
@require_http_methods(["GET","POST"])
def judge_detail(request,pk):
    entry=get_object_or_404(judge_entries(request.user),pk=pk)
    if request.method=="POST":
        if request.POST.get("action")!="conflict" or len(request.POST.get("note",""))>1000:
            return recovery_response(400, template="recovery_status.html", detail="Only a conflict flag may be submitted.")
        from .services import save_judge_conflict
        save_judge_conflict(pk,request.user.pk,request.POST.get("note",""))
        messages.success(request,"Conflict flag saved. This entry has been removed from your judging list. Organisers can review it.")
        return redirect("judge_dashboard")
    return render(request,"operations/judge_detail.html",{"nomination":entry,"answer_rows":list(zip(["What changed?","Who benefited?","How do you know?","Will it last?"],entry.response.answers.values())),"category_rows":list(zip(entry.question_snapshot,entry.response.category_answers)),"conflict":ConflictFlag.objects.filter(judge=request.user,nomination=entry).first()})

def private_file_response(item):
    try:
        response=FileResponse(item.file.open("rb"),as_attachment=True,filename=item.original_name,content_type=item.content_type)
    except FileNotFoundError:
        raise Http404
    response["Cache-Control"]="private, no-store"
    response["Content-Security-Policy"]="sandbox; default-src 'none'"
    response["Referrer-Policy"]="no-referrer"
    return response

@never_cache
def nominee_evidence(request,token,pk):
    entry=entry_for_token(token)
    item=get_object_or_404(Evidence,pk=pk,nomination=entry)
    return private_file_response(item)

@never_cache
@login_required
def staff_evidence(request,pk):
    item=get_object_or_404(Evidence,pk=pk)
    if not organiser(request.user) and not judge_entries(request.user).filter(pk=item.nomination_id).exists():
        raise Http404
    return private_file_response(item)

def public_art(request,kind):
    from .models import SiteContent
    field={"story-stone":"story_stone_image","keystone":"keystone_image","bridge-scene":"bridge_scene_image","story-stone-front":"story_stone_front_image","keystone-front":"keystone_front_image"}.get(kind)
    site=SiteContent.objects.first()
    if not field or not site:
        raise Http404
    image=getattr(site,field)
    if not image:
        raise Http404
    try:
        return FileResponse(image.open("rb"),content_type="image/png")
    except FileNotFoundError:
        raise Http404

def public_logo(request,kind,pk):
    model={"sponsor":Sponsor,"supporter":Supporter}.get(kind)
    if model is None:
        raise Http404
    item=get_object_or_404(model,pk=pk)
    if not item.logo:
        raise Http404
    try:
        return FileResponse(item.logo.open("rb"),content_type="image/png" if item.logo.name.lower().endswith(".png") else "image/jpeg")
    except FileNotFoundError:
        raise Http404

@never_cache
@organiser_required
def outbox(request):
    return render(request,"operations/outbox.html",{"jobs":Outbox.objects.all()[:200]})

def csv_safe(value):
    value=str(value)
    return "'"+value if value.lstrip().startswith(("=","+","-","@","\t","\r")) else value

@never_cache
@organiser_required
def export_nominations(request):
    entries=Nomination.objects.select_related("edition","category").filter(anonymised_at__isnull=True)
    if request.GET.get("status"):
        entries=entries.filter(status=request.GET["status"])
    if request.GET.get("edition"):
        if not request.GET["edition"].isdigit():
            return HttpResponse("Edition must be a numeric identifier.",status=400)
        entries=entries.filter(edition_id=request.GET["edition"])
    response=HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"]='attachment; filename="nominations.csv"'
    writer=csv.writer(response)
    writer.writerow(["Reference","Edition","Category","Nominee","Nominee email","Nominee organisation","Nominator","Nominator email","Nominator relationship","Status","Completed","Publication consent","Nomination answers","Response answers","Category answers"])
    import json
    for entry in entries:
        detail=getattr(entry,"response",None)
        row=[entry.pk,entry.edition.label,entry.category.name,entry.nominee_name,entry.nominee_email,entry.nominee_organisation,entry.nominator_name,entry.nominator_email,entry.nominator_relationship,entry.get_status_display(),str(detail.completed_at) if detail else "",detail.publication_consent if detail else False,json.dumps(entry.nomination_answers),json.dumps(detail.answers) if detail else "",json.dumps(detail.category_answers) if detail else ""]
        writer.writerow([csv_safe(value) for value in row])
    return response

def health(request):
    from django.db import connection
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
        cursor.fetchone()
    return HttpResponse("ok",content_type="text/plain")


from django.core.paginator import Paginator
from django.db.models import Q
from django.core.exceptions import ValidationError
from .services import transition_status,renew_private_link,anonymise_nomination,process_outbox,schedule_reminders

@never_cache
@login_required
def organiser_dashboard(request):
    if not organiser(request.user):
        return redirect("judge_dashboard")
    entries=Nomination.objects.select_related("edition","category").filter(anonymised_at__isnull=True).order_by("-created_at")
    status=request.GET.get("status","")
    if status:
        entries=entries.filter(status=status)
    if request.GET.get("edition","").isdigit():
        entries=entries.filter(edition_id=request.GET["edition"])
    search=request.GET.get("q","")[:180]
    if search:
        entries=entries.filter(Q(nominee_name__icontains=search)|Q(nominee_email__icontains=search)|Q(nominator_name__icontains=search))
    return render(request,"operations/dashboard.html",{"page_obj":Paginator(entries,30).get_page(request.GET.get("page")),"statuses":Nomination.Status.choices,"selected_status":status,"search":search,"conflicts":ConflictFlag.objects.select_related("judge","nomination").all()[:50]})

@never_cache
@organiser_required
@require_http_methods(["GET","POST"])
def organiser_detail(request,pk):
    entry=get_object_or_404(Nomination.objects.select_related("edition","category"),pk=pk)
    if request.method=="POST":
        try:
            action=request.POST.get("action")
            if action=="status":
                transition_status(entry,request.POST.get("status",""))
                messages.success(request,"Status updated. Publication still requires separate approval.")
            elif action in {"reopen","renew"}:
                renew_private_link(entry,reopen=action=="reopen")
                messages.success(request,"Previous private link revoked; replacement invitation queued. Reopening also removes judging eligibility and publication approval until completed again.")
            elif action=="withdraw_publication":
                if hasattr(entry,"response"):
                    entry.response.publication_consent=False
                    entry.response.save(update_fields=["publication_consent"])
                Result.objects.filter(nomination=entry).update(approved=False)
                messages.success(request,"Publication consent withdrawn and public approvals removed. The completed entry remains eligible for private judging.")
            elif action=="anonymise":
                if request.POST.get("confirm")!="on":
                    raise ValidationError("Confirm irreversible deletion before continuing.")
                anonymise_nomination(entry)
                messages.success(request,"Entry anonymised. Private links, response, files, results, conflicts and related email payloads have been removed. Backups require separate authorised handling.")
            else:
                return recovery_response(400, template="recovery_status.html", detail="Unknown operation")
        except ValidationError as exc:
            messages.error(request," ".join(exc.messages))
        return redirect("organiser_detail",pk=pk)
    response=getattr(entry,"response",None)
    return render(request,"operations/nomination_detail.html",{"nomination":entry,"response":response,"statuses":Nomination.Status.choices,"category_rows":list(zip(entry.question_snapshot,response.category_answers)) if response else [],"entry_jobs":entry.outbox_set.all()})

@never_cache
@organiser_required
@require_http_methods(["GET","POST"])
def outbox_detail(request,pk):
    from .models import EmailTemplate
    from .mailing import render_email
    from .forms import OutboxEditForm
    from .services import edit_outbox,retry_outbox
    job=get_object_or_404(Outbox,pk=pk)
    editable=job.state in {"queued","failed"}
    edit_form=OutboxEditForm(request.POST if request.method=="POST" and request.POST.get("action")=="edit" else None,instance=job) if editable else None
    if request.method=="POST" and request.POST.get("action")=="edit":
        if editable and edit_form.is_valid():
            if not edit_outbox(pk,{name:edit_form.cleaned_data[name] for name in ("recipient","custom_subject","custom_body")}):
                return recovery_response(409, template="recovery_status.html", detail="Email changed or was deleted; reload before editing.")
            messages.success(request,"Pending email updated without creating another job. No delivery is claimed.")
            return redirect("outbox_detail",pk=pk)
        if not editable:
            return recovery_response(400, template="recovery_status.html", detail="Processed messages cannot be edited or silently resent.")
    elif request.method=="POST":
        if request.POST.get("action")=="retry" and job.state=="failed":
            if not retry_outbox(pk):
                return recovery_response(409, template="recovery_status.html", detail="Email changed or was deleted; retry refused.")
            messages.success(request,"Retry queued for the configured transport. No new job was created.")
        else:
            messages.error(request,"Only failed jobs can be retried. Captures are not deliveries and are never silently resent by a transport switch.")
        return redirect("outbox_detail",pk=pk)
    subject,body="",""
    try:
        subject,body=render_email(EmailTemplate.objects.get(key=job.kind),job.context)
        subject=job.custom_subject or subject
        body=job.custom_body or body
    except (EmailTemplate.DoesNotExist,ValueError,KeyError):
        body="Template invalid or missing. Correct it in management before retrying."
    captured=""
    if job.capture_path:
        base=(settings.VAR_DIR/"captures").resolve()
        path=base/job.capture_path
        if path.resolve().is_relative_to(base) and path.is_file():
            captured=path.read_text(encoding="utf-8",errors="replace")
    return render(request,"operations/outbox_detail.html",{"job":job,"email_subject":subject,"email_body":body,"captured":captured,"edit_form":edit_form})

@never_cache
@organiser_required
@require_http_methods(["POST"])
def run_outbox(request):
    reminders=schedule_reminders()
    count=process_outbox()
    messages.success(request,f"Processed {count} jobs; queued {reminders} due reminders. Captured locally means NOT SENT. Review each state below.")
    return redirect("outbox")
