from django.conf import settings
from .models import SiteContent, Edition, Event, Category, ProgrammeItem, Sponsor, Supporter, MakerCredit

def site_context(request):
    edition = Edition.objects.filter(is_current=True).first()
    if getattr(request,"resolver_match",None) and request.resolver_match.url_name=="results" and request.GET.get("edition"):
        edition=Edition.objects.filter(slug=request.GET["edition"]).first()
    from .services import public_results
    events = {e.kind:e for e in Event.objects.filter(edition=edition)}
    categories=list(Category.objects.filter(edition=edition))
    sponsors=list(Sponsor.objects.filter(edition=edition).select_related("category"))
    category_sponsors={s.category_id:s for s in sponsors if s.slot_type=="category"}
    for category in categories:
        category.current_sponsor=category_sponsors.get(category.pk)
    site=SiteContent.objects.first()
    return {"site":site, "welcome_languages":site.welcome_languages if site else [], "headline_sponsor":next((s for s in sponsors if s.slot_type=="headline"),None), "festival_sponsor":next((s for s in sponsors if s.slot_type=="festival"),None), "edition":edition, "editions":Edition.objects.all(), "events":events, "categories":categories, "festival_programme":ProgrammeItem.objects.filter(event=events.get("festival")), "awards_programme":ProgrammeItem.objects.filter(event=events.get("awards")), "sponsors":sponsors, "supporters":Supporter.objects.filter(edition=edition), "makers":MakerCredit.objects.filter(edition=edition,approved=True), "public_results":public_results(edition), "is_local_preview":settings.DEBUG}
