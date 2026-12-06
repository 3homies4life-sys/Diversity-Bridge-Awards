from django.core.management.base import BaseCommand, CommandError
from awards.uploads import reconcile_private_uploads


class Command(BaseCommand):
    help = "Remove aged unreferenced private uploads/staging files after crashes or outer transaction rollback."

    def add_arguments(self, parser):
        parser.add_argument("--min-age-seconds", type=int, default=3600,
            help="Grace period (default 3600). Use zero only during quiescent maintenance/tests.")

    def handle(self, *args, **options):
        if options["min_age_seconds"] < 0:
            raise CommandError("Minimum age cannot be negative")
        removed = reconcile_private_uploads(options["min_age_seconds"])
        self.stdout.write(f"Removed {removed} unreferenced private upload files.")
