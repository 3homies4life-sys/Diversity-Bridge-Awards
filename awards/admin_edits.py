"""Transactional mutation boundary for editable private Django-admin records."""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F

from .models import Category, Edition, FestivalInterest, Nomination, NomineeResponse, Outbox, Result

COMPLETED_STATUSES = {"complete", "shortlisted", "finalist", "winner"}

EDIT_FIELDS = {
    Result:("nomination_id", "edition_id", "category_id", "kind", "name", "summary", "quote", "approved"),
    FestivalInterest:("edition_id", "group_name", "contact_name", "email", "contributions", "notes", "consent"),
}


class PrivateEditConflict(ValidationError):
    """The validated form no longer has an eligible current mutation target."""


def _fence_existing(model, pk, *, using="default", identity=None):
    """Lock only a current matching row; UPDATE never falls back to INSERT."""
    queryset = model.objects.using(using).filter(pk=pk, **(identity or {}))
    field = model._meta.pk.attname
    queryset.update(**{field:F(field)})
    return queryset.select_for_update().first()


def lock_private_deletion(instance, *, using="default"):
    """Fence parent then target BEFORE pre_delete purges personal admin logs.

    The collector's own transaction retains these locks through its SQL delete.
    This covers model/queryset, admin single/bulk, cascades and retention.
    """
    model = type(instance)
    parent_fields = [field for field in ("nomination_id", "festival_interest_id")
        if any(item.attname == field for item in model._meta.concrete_fields)]
    identity = model.objects.using(using).filter(pk=instance.pk).values(*parent_fields).first() if parent_fields else {}
    if identity is None:
        return
    if identity.get("nomination_id"):
        _fence_existing(Nomination, identity["nomination_id"], using=using)
    if identity.get("festival_interest_id"):
        _fence_existing(FestivalInterest, identity["festival_interest_id"], using=using)
    current = _fence_existing(model, instance.pk, using=using, identity=identity)
    if not current and model.objects.using(using).filter(pk=instance.pk).exists():
        raise PrivateEditConflict("Record parent changed; reload before deleting.")


def _lock_result_parents(parent_ids):
    # Match workflow services: nomination first, edition next, children last.
    # A real UPDATE also fences SQLite, where select_for_update is a no-op.
    parents = {}
    for pk in sorted(parent_ids):
        parent = _fence_existing(Nomination, pk)
        if parent:
            parents[pk] = parent
    for pk in sorted({parent.edition_id for parent in parents.values()}):
        Edition.objects.select_for_update().get(pk=pk)
    return parents


def _require_completed_parents(parents, parent_ids):
    categories = {category.pk:category for category in Category.objects.select_for_update().filter(
        pk__in={parent.category_id for parent in parents.values()}).order_by("pk")}
    for pk in sorted(parent_ids):
        parent = parents.get(pk)
        if not parent or parent.anonymised_at or parent.status not in COMPLETED_STATUSES:
            raise PrivateEditConflict("Nomination is no longer eligible; no changes saved.")
        category = categories.get(parent.category_id)
        if not category or category.edition_id != parent.edition_id:
            raise PrivateEditConflict("Nomination category/edition changed; no changes saved.")
        response = NomineeResponse.objects.select_for_update().filter(nomination_id=pk).first()
        if not response or response.completed_at is None:
            raise PrivateEditConflict("Response is no longer complete; no changes saved.")


@transaction.atomic
def guarded_private_admin_save(obj, *, change, audit):
    """Persist allowlisted fields only; audit the successful mutation before unlock."""
    model = type(obj)
    if model is Outbox:
        from .services import _locked_outbox, edit_outbox
        if not change:
            raise PrivateEditConflict("Outbox jobs cannot be added here.")
        current = _locked_outbox(obj.pk)
        fields = {name:getattr(obj,name) for name in ("recipient", "custom_subject", "custom_body")}
        if not current or not edit_outbox(obj.pk, fields):
            raise PrivateEditConflict("Email changed or was deleted; no changes saved.")
        for name,value in fields.items():
            setattr(current,name,value)
        audit(current)
        return current
    if model not in EDIT_FIELDS:
        raise ValidationError("This private record has no guarded editor.")
    if not change and (model is not Result or obj.pk is not None or not obj._state.adding):
        raise PrivateEditConflict("Only genuinely new results may be inserted here.")
    identity = {}
    if model is Result:
        identity = Result.objects.filter(pk=obj.pk).values("nomination_id").first() if change else {}
        if identity is None:
            raise PrivateEditConflict("Record was deleted; no changes saved. Reload the record.")
        parent_ids = {obj.nomination_id}
        if change:
            parent_ids.add(identity["nomination_id"])
        if None in parent_ids:
            raise PrivateEditConflict("Choose a current nomination.")
        parents = _lock_result_parents(parent_ids)
        _require_completed_parents(parents, parent_ids)
    # Target fence follows parent locks, and precedes fresh reads and audit purge.
    if change and not _fence_existing(model, obj.pk, identity=identity):
        raise PrivateEditConflict("Record changed or was deleted; no changes saved. Reload the record.")
    try:
        obj.full_clean()
    except ValidationError as exc:
        raise PrivateEditConflict("Record is no longer eligible; no changes saved. Reload the record.") from exc
    if change:
        fields = {name:getattr(obj,name) for name in EDIT_FIELDS[model]}
        if not model.objects.filter(pk=obj.pk, **identity).update(**fields):
            raise PrivateEditConflict("Record was deleted; no changes saved.")
    else:
        obj.save(force_insert=True)
    audit(obj)
    return obj
