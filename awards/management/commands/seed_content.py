import json
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction
from awards.models import SiteContent,Edition,Category,Event,ProgrammeItem,EmailTemplate
from awards.mailing import DEFAULT_EMAILS
class Command(BaseCommand):
    help="Import supplied first-edition content, without overwriting CMS edits or inventing recipients/dates."
    @transaction.atomic
    def handle(self,*args,**options):
        data=json.loads((settings.BASE_DIR/"content_seed.json").read_text(encoding="utf-8"))
        site_defaults={**data["site"],"welcome_languages":data.get("welcome_languages",[])}
        SiteContent.objects.get_or_create(pk=1,defaults=site_defaults)
        edition_data=data["edition"].copy()
        slug=edition_data.pop("slug")
        edition,_=Edition.objects.get_or_create(slug=slug,defaults={**edition_data,"is_current":not Edition.objects.filter(is_current=True).exists()})
        for category in data["categories"]:
            fields=category.copy()
            slug=fields.pop("slug")
            Category.objects.get_or_create(edition=edition,slug=slug,defaults=fields)
        for event_data in data["events"]:
            fields=event_data.copy()
            kind=fields.pop("kind")
            if kind=="festival":
                fields.setdefault("dress_code","")
            event,_=Event.objects.get_or_create(edition=edition,kind=kind,defaults=fields)
            for item in data.get(kind+"_programme",[]):
                fields=item.copy()
                position=fields.pop("position")
                ProgrammeItem.objects.get_or_create(event=event,position=position,defaults=fields)
        for key,(subject,body) in DEFAULT_EMAILS.items():
            EmailTemplate.objects.get_or_create(key=key,defaults={"subject":subject,"body":body})
        self.stdout.write(self.style.SUCCESS(f"Seed ready: {Category.objects.filter(edition=edition).count()} categories, {Event.objects.filter(edition=edition).count()} events. CMS edits preserved. No users, nominees, winners or sponsors created."))
