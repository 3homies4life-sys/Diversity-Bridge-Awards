from django.core.management.base import BaseCommand, CommandError
from awards.services import reconcile_private_captures


class Command(BaseCommand):
    help = "Remove aged untracked private EML captures after crashes or rollbacks."

    def add_arguments(self, parser):
        parser.add_argument("--min-age-seconds", type=int, default=3600,
            help="Grace period (default 3600). Use zero only during quiescent maintenance.")

    def handle(self, *args, **options):
        try:
            removed = reconcile_private_captures(options["min_age_seconds"])
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(f"Removed {removed} orphan private captures.")
