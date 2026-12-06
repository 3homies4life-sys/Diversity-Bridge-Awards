import time
from django.core.management.base import BaseCommand
from awards.services import schedule_reminders,process_outbox,apply_retention,reconcile_private_captures
from awards.uploads import reconcile_private_uploads
class Command(BaseCommand):
    help="Capture/send due email jobs, schedule configured reminders and apply confirmed retention. Default is one pass."
    def add_arguments(self,parser):
        parser.add_argument("--loop",action="store_true",help="Run every 15 seconds until stopped")
    def handle(self,*args,**options):
        while True:
            reminders=schedule_reminders()
            processed=process_outbox()
            retained=apply_retention()
            orphans=reconcile_private_uploads()
            captures=reconcile_private_captures()
            if processed or reminders or retained or orphans or captures or not options["loop"]:
                self.stdout.write(f"Processed {processed}; queued reminders {reminders}; retention actions {retained}; orphan uploads removed {orphans}; orphan captures removed {captures}. Captured locally is NOT sent.")
            if not options["loop"]:
                return
            try:
                time.sleep(15)
            except KeyboardInterrupt:
                return
