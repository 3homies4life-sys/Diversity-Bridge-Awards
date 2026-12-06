from django.conf import settings
from django.core.management.base import BaseCommand,CommandError
from awards.models import Edition,Event,SiteContent
class Command(BaseCommand):
    help="Report live launch blockers honestly; does not claim DNS, email delivery, ticket accounts or accessibility approval."
    def add_arguments(self,parser):
        parser.add_argument("--strict",action="store_true")
    def handle(self,*args,**options):
        blockers=[]
        if settings.DEBUG:
            blockers.append("Local preview DEBUG is on; production needs DEBUG=0, approved domain, HTTPS, environment secret and configured allowed hosts.")
        if settings.EMAIL_TRANSPORT!="smtp" or not settings.EMAIL_HOST or not settings.ORGANISER_EMAIL or settings.DEFAULT_FROM_EMAIL.endswith("@localhost"):
            blockers.append("SMTP sending address, organiser recipient and authenticated transport are not configured. Captured mail is NOT sent.")
        edition=Edition.objects.filter(is_current=True).first()
        if not edition:
            blockers.append("No current edition; run seed_content and confirm edition settings.")
        else:
            if not edition.nomination_deadline or not edition.response_deadline:
                blockers.append("Approved nomination window / response deadline missing.")
            if not edition.reminders_confirmed:
                blockers.append("Reminder timing is unapproved; no reminders will be scheduled.")
            if not edition.awards_night_date or not edition.retention_policy_confirmed:
                blockers.append("Retention period / policy not approved. Automatic personal-data deletion is disabled.")
            for kind in ["festival","awards"]:
                event=Event.objects.filter(edition=edition,kind=kind).first()
                if not event or not event.event_date or not event.venue:
                    blockers.append(f"{kind}: approved date, venue and access arrangements missing.")
                if not event or not event.ticket_embed_url:
                    blockers.append(f"{kind}: authorised ticket provider/event identifier/open sale is not configured.")
        for blocker in blockers:
            self.stdout.write("BLOCKER: "+blocker)
        self.stdout.write("MANUAL LAUNCH GATES: client approval of answer limits and file policy; legal/privacy basis and retention wording; real organiser/judge assignments; SPF/DKIM/DMARC and delivery checks; domain/TLS/hosting/backups; ticket-provider account test; approved content/maker/sponsor permissions; team journey and WCAG 2.2 AA acceptance. These are not certified by this command.")
        self.stdout.write(f"{len(blockers)} configuration blockers. Local functionality may be tested without live approval.")
        if blockers and options["strict"]:
            raise CommandError("Live launch blocked; resolve and verify the listed decisions.")
