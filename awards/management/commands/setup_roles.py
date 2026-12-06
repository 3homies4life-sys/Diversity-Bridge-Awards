from django.core.management.base import BaseCommand
from django.contrib.auth.models import Group,Permission
class Command(BaseCommand):
    help="Create organiser/judge permission groups, without creating accounts. First user: createsuperuser."
    def handle(self,*args,**options):
        organisers,_=Group.objects.get_or_create(name="Awards organisers")
        organisers.permissions.set(Permission.objects.filter(content_type__app_label="awards"))
        judges,_=Group.objects.get_or_create(name="Awards judges")
        judges.permissions.clear()
        editors,_=Group.objects.get_or_create(name="Awards content editors")
        editors.permissions.set(Permission.objects.filter(content_type__app_label="awards",content_type__model__in=["sitecontent","category","event","programmeitem","sponsor","supporter","makercredit"]))
        self.stdout.write("Roles ready: Awards organisers; Awards content editors (public content only, no private results/entries or edition settings); Awards judges (category-scoped read-only plus conflict flags). Admin user management requires a superuser. No accounts created.")
