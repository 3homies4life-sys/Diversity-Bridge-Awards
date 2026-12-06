"""A deliberately narrow, permission-checked public-content workspace."""
from functools import wraps
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import render
from django.views.decorators.http import require_safe
from . import models
from .views import StaffLoginView
from django.urls import reverse_lazy


class EditorLoginView(StaffLoginView):
    template_name = 'editor/login.html'
    next_page = reverse_lazy('editor_home')


CREATABLE = {'programme': 'programme item', 'partners': 'partner', 'supporters': 'supporter', 'makers': 'maker credit'}


def can_add(user, section, model):
    return section in CREATABLE and can_edit(user, model) and user.has_perm(f'awards.add_{model._meta.model_name}')


SECTIONS = {
    'wording': (models.SiteContent, 'Public wording', 'Headings, introductions and the story behind the awards.'),
    'contact': (models.SiteContent, 'Contact & welcome', 'Public email, phone, postal address, social links and welcomes.'),
    'artwork': (models.SiteContent, 'Public artwork', 'All five award views, alternative text and visible captions.'),
    'events': (models.Event, 'Dates, venues & tickets', 'Confirmed event details, access and safe ticket-provider settings.'),
    'programme': (models.ProgrammeItem, 'Programme', 'Times, running order and descriptions.'),
    'awards': (models.Category, 'Awards & questions', 'Award descriptions, three questions and answer word limits.'),
    'partners': (models.Sponsor, 'Partners', 'Named sponsorship placements and safe public logos.'),
    'supporters': (models.Supporter, 'Supporters', 'Supporter names, logos and optional website links.'),
    'makers': (models.MakerCredit, 'Makers', 'Approved public maker credits.'),
    'editions': (models.Edition, 'Years & publication', 'Edition labels, confirmed deadlines and public result stage.'),
    'results': (models.Result, 'Results', 'Review public wording and approval, without opening private submissions.'),
}


def can_edit(user, model):
    return user.is_active and user.is_staff and user.has_perm(f'awards.change_{model._meta.model_name}')


def editor_required(view):
    @login_required(login_url='editor_login')
    @wraps(view)
    def protected(request, *args, **kwargs):
        if not any(can_edit(request.user, spec[0]) for spec in SECTIONS.values()):
            raise PermissionDenied('Your account does not have website editing permission. Ask your administrator.')
        return view(request, *args, **kwargs)
    return protected


@editor_required
@require_safe
def home(request):
    sections = [dict(key=key, title=title, description=description) for key, (model, title, description) in SECTIONS.items() if can_edit(request.user, model)]
    return render(request, 'editor/home.html', {'sections': sections, 'title': 'Website editor'})


def section_spec(request, section):
    from django.http import Http404
    if section not in SECTIONS:
        raise Http404
    spec = SECTIONS[section]
    if not can_edit(request.user, spec[0]):
        raise PermissionDenied('Your account cannot edit this section.')
    return spec


@editor_required
@require_safe
def help_page(request):
    return render(request, 'editor/help.html', {'title': 'Help with website editing'})


@editor_required
@require_safe
def section_list(request, section):
    from django.shortcuts import redirect
    model, title, description = section_spec(request, section)
    if model is models.SiteContent:
        return redirect('editor_edit', section=section, pk=1)
    rows = editable_rows(request, model)
    return render(request, 'editor/list.html', {'title': title, 'description': description, 'section': section, 'rows': rows, 'can_add': can_add(request.user, section, model)})


from django.db import transaction


def result_approver(user):
    from .services import organiser
    return organiser(user) and can_edit(user, models.Result)


def editable_rows(request, model):
    rows = model.objects.all()
    if model is models.Result and not result_approver(request.user):
        from django.db.models import Q
        rows = rows.filter(approved=True, nomination__anonymised_at__isnull=True,
            nomination__response__publication_consent=True, nomination__response__completed_at__isnull=False,
            nomination__status__in=['complete', 'shortlisted', 'finalist', 'winner']).filter(
                Q(edition__results_stage='winners') | Q(edition__results_stage='finalists', kind='finalist'))
    return rows


@editor_required
@transaction.atomic
def edit(request, section, pk=None):
    from django.contrib import messages
    from django.shortcuts import get_object_or_404, redirect
    from django.http import Http404, HttpResponseNotAllowed
    from .editor_forms import FORMS
    if request.method not in {'GET', 'HEAD', 'POST'}:
        return HttpResponseNotAllowed(['GET', 'HEAD', 'POST'])
    model, title, description = section_spec(request, section)
    if section not in FORMS:
        raise Http404
    if pk is None:
        if model is models.SiteContent:
            raise Http404
        if not can_add(request.user, section, model):
            raise PermissionDenied('Your account cannot add items in this section.')
        obj = model()
        title = 'Add ' + CREATABLE[section]
    else:
        obj = get_object_or_404(editable_rows(request, model), pk=pk)
    if model is models.Result and request.method == 'POST':
        from .admin_edits import _fence_existing
        _fence_existing(models.Nomination, obj.nomination_id)
        obj = get_object_or_404(editable_rows(request, model).select_for_update(), pk=pk)
    form_class = FORMS[section]
    if model is models.Result and result_approver(request.user):
        from .editor_forms import ResultApprovalForm
        form_class = ResultApprovalForm
    choices_refreshed = section == 'partners' and request.method == 'POST' and request.POST.get('action') == 'refresh_choices'
    if choices_refreshed:
        # A no-JS refresh is not a save or an invalid submission. Keep text,
        # re-evaluate available places, and never pretend to retain a new upload.
        initial = {name: request.POST.get(name, '') for name in form_class.Meta.fields if name != 'logo'}
        if initial.get('slot_type') != 'category':
            initial['category'] = ''
        form = form_class(instance=obj, initial=initial)
        if str(initial.get('category')) not in {str(pk) for pk in form.fields['category'].queryset.values_list('pk', flat=True)}:
            form.initial['category'] = ''
    else:
        form = form_class(request.POST if request.method == 'POST' else None, request.FILES or None, instance=obj)
    public_url = public_page_for(section, obj)
    if request.method == 'POST' and not choices_refreshed and form.is_valid():
        if model is models.Result:
            from .admin_edits import guarded_private_admin_save
            from django.core.exceptions import ValidationError
            try:
                guarded_private_admin_save(form.save(commit=False), change=True, audit=lambda current: None)
            except ValidationError as exc:
                form.add_error(None, '; '.join(exc.messages))
        elif model is models.Sponsor:
            from django.db import IntegrityError
            original_logo = model.objects.filter(pk=pk).values_list('logo', flat=True).first() if pk else ''
            try:
                # Isolate a late uniqueness failure without breaking this request's
                # surrounding transaction or removing the database constraints.
                with transaction.atomic():
                    form.save()
            except IntegrityError:
                logo = form.instance.logo
                if logo and logo.name != original_logo and logo._committed:
                    logo.storage.delete(logo.name)
                form.add_error(None, 'This partner was not saved; its place may have just been assigned. Edit the existing partner from the Partners list, or choose another available place and try again.')
        else:
            form.save()
        if not form.errors:
            messages.success(request, f'{title} saved. You can check the public page now.')
            if request.POST.get('action') == 'view':
                return redirect(public_url)
            return redirect('editor_edit', section=section, pk=obj.pk)
    return render(request, 'editor/edit.html', {'title': title, 'description': description, 'form': form, 'object': obj, 'public_url': public_url, 'section': section, 'choices_refreshed': choices_refreshed, 'can_delete_partner': section == 'partners' and bool(obj.pk) and request.user.has_perm('awards.delete_sponsor'), 'field_groups': grouped_fields(section, form)})


@editor_required
@transaction.atomic
def delete_partner(request, pk):
    from django.contrib import messages
    from django.shortcuts import redirect
    from django.http import HttpResponseNotAllowed
    if request.method not in {'GET', 'HEAD', 'POST'}:
        return HttpResponseNotAllowed(['GET', 'HEAD', 'POST'])
    if not can_edit(request.user, models.Sponsor) or not request.user.has_perm('awards.delete_sponsor'):
        raise PermissionDenied('Your account cannot delete partners.')
    obj = models.Sponsor.objects.select_related('edition', 'category').filter(pk=pk).first()
    if obj is None:
        messages.info(request, 'This partner is no longer available. Nothing has been deleted by this request.')
        return redirect('editor_section', section='partners')
    if request.method == 'POST' and request.POST.get('confirm') == 'delete':
        from django.db.models import F
        from django.contrib.admin.models import LogEntry, DELETION
        from django.contrib.contenttypes.models import ContentType
        # A write fence also serialises SQLite writers; never delete a cached target.
        models.Sponsor.objects.filter(pk=pk).update(id=F('id'))
        obj = models.Sponsor.objects.select_for_update().filter(pk=pk).first()
        if obj is not None:
            LogEntry.objects.create(user=request.user, content_type=ContentType.objects.get_for_model(models.Sponsor),
                object_id=str(obj.pk), object_repr=str(obj)[:200], action_flag=DELETION,
                change_message='Deleted partner through website editor.')
            name = obj.name
            obj.delete()
            messages.success(request, f'{name} deleted. Its public name and logo have been removed; the partner place is available again.')
        else:
            messages.info(request, 'This partner is no longer available. Nothing has been deleted by this request.')
        return redirect('editor_section', section='partners')
    return render(request, 'editor/delete_partner.html', {'title': 'Delete partner', 'object': obj})


@editor_required
@transaction.atomic
def disconnect_booking(request, pk):
    from django.contrib import messages
    from django.contrib.admin.models import LogEntry, CHANGE
    from django.contrib.contenttypes.models import ContentType
    from django.http import HttpResponseNotAllowed
    from django.shortcuts import get_object_or_404, redirect
    if request.method not in {'GET', 'HEAD', 'POST'}:
        return HttpResponseNotAllowed(['GET', 'HEAD', 'POST'])
    section_spec(request, 'events')
    rows = editable_rows(request, models.Event)
    obj = get_object_or_404(rows.select_related('edition'), pk=pk)
    if request.method == 'POST' and request.POST.get('confirm') == 'disconnect':
        # Update only booking fields on an existing row: never save a stale
        # whole Event, recreate a deleted row, or follow posted field/target IDs.
        if rows.filter(pk=pk).update(ticket_provider='none', provider_event_id='', ticket_sales_open=False):
            LogEntry.objects.create(user=request.user, content_type=ContentType.objects.get_for_model(models.Event),
                object_id=str(pk), object_repr=str(obj)[:200], action_flag=CHANGE,
                change_message='Disconnected ticket booking through website editor. Event and programme preserved.')
            messages.success(request, 'Ticket booking disconnected. Visitors now see Tickets coming soon. The event page and the event in your ticket service have not been deleted.')
        return redirect('editor_edit', section='events', pk=pk)
    return render(request, 'editor/disconnect_booking.html', {'title': 'Disconnect ticket booking', 'object': obj})


def grouped_fields(section, form):
    groups = {
        'wording': [('Home & About', ['brand_name', 'hero_title', 'hero_intro', 'about_intro']), ('Award story', ['award_story_eyebrow', 'award_story_heading', 'award_story_intro']), ('Story Stone', ['story_stone_eyebrow', 'story_stone_heading', 'story_stone_copy']), ('Keystone', ['keystone_eyebrow', 'keystone_heading', 'keystone_copy']), ('Materials & makers', ['award_concept_note', 'maker_ethics_copy'])],
        'contact': [('Public contact details', ['contact_email', 'phone', 'charity_number', 'postal_address', 'charity_website_url']), ('Social profile links — About & footer', ['youtube_url', 'facebook_url', 'linkedin_url', 'x_url', 'instagram_url']), ('A warm welcome', ['welcome_note', 'welcome_lines'])],
        'artwork': [(label, [prefix + suffix for suffix in ['_image', '_image_alt', '_caption']]) for prefix, label in [('bridge_scene', 'Full award set'), ('story_stone', 'Story Stone — three-quarter view'), ('story_stone_front', 'Story Stone — front view'), ('keystone', 'Keystone — three-quarter view'), ('keystone_front', 'Keystone — front view')]],
        'events': [('Event details', ['edition', 'kind', 'title', 'event_date', 'venue']), ('What visitors need to know', ['dress_code', 'access_details', 'price_label']), ('Ticket booking', ['ticket_provider', 'provider_event_id', 'ticket_sales_open'])],
        'awards': [('Award details', ['edition', 'name', 'position', 'audience', 'summary', 'description', 'object_type', 'special_requirement', 'tags'])] + [(f'Judging question {i}', [f'question_{i}', f'question_limit_{i}']) for i in range(1, 4)],
        'editions': [('Year & public results', ['label', 'year', 'results_stage']), ('Confirmed deadlines', ['nomination_deadline', 'response_deadline']), ('Nomination answer word limits', [name for name in form.fields if name.startswith('nomination_limit_')]), ('Nominee answer word limits', [name for name in form.fields if name.startswith('response_limit_')])],
    }.get(section, [('Public details', list(form.fields))])
    return [{'title': title, 'anchor': f'part-{i}', 'fields': [form[name] for name in names if name in form.fields]} for i, (title, names) in enumerate(groups, 1)]


def public_page_for(section, obj):
    from django.urls import reverse
    page = {'wording': 'home', 'contact': 'about', 'artwork': 'awards', 'awards': 'awards', 'partners': 'partner', 'supporters': 'partner', 'makers': 'awards', 'editions': 'results', 'results': 'results'}.get(section, 'festival')
    if section == 'events':
        page = 'festival' if obj.kind == 'festival' else 'awards'
    return reverse(page)

