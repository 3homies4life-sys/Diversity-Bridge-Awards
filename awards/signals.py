from pathlib import Path
from django.conf import settings
from django.db.models.signals import post_delete
from django.dispatch import receiver
from .models import Evidence,Outbox,Sponsor,Supporter
@receiver(post_delete,sender=Evidence)
def delete_evidence_file(sender,instance,using="default",**kwargs):
    if instance.file:
        from django.db import transaction
        storage,name=instance.file.storage,instance.file.name
        transaction.on_commit(lambda:storage.delete(name),using=using,robust=True)
@receiver(post_delete,sender=Outbox)
def delete_capture(sender,instance,using="default",**kwargs):
    from django.db import transaction
    from .services import delete_capture_files
    pk,capture_path=instance.pk,instance.capture_path
    transaction.on_commit(lambda:delete_capture_files(pk,capture_path),using=using,robust=True)
@receiver(post_delete,sender=Sponsor)
@receiver(post_delete,sender=Supporter)
def delete_logo(sender,instance,using="default",**kwargs):
    if instance.logo:
        from django.db import transaction
        storage, name = instance.logo.storage, instance.logo.name
        def cleanup():
            # Imported/shared paths must survive until the last reference goes.
            if not any(model.objects.using(using).filter(logo=name).exists() for model in (Sponsor, Supporter)):
                storage.delete(name)
        transaction.on_commit(cleanup, using=using, robust=True)


from django.db.models.signals import pre_delete
from .models import Nomination,NomineeResponse,FestivalInterest,ConflictFlag,Result

def purge_private_admin_logs(instance,using="default"):
    from django.contrib.admin.models import LogEntry
    from django.contrib.contenttypes.models import ContentType
    content_type=ContentType.objects.db_manager(using).get_for_model(type(instance))
    LogEntry.objects.using(using).filter(content_type=content_type,object_id=str(instance.pk)).delete()

def private_record_deleted(sender,instance,using="default",**kwargs):
    from .admin_edits import lock_private_deletion
    lock_private_deletion(instance,using=using)
    purge_private_admin_logs(instance,using=using)
for private_model in [Nomination,NomineeResponse,Evidence,Outbox,FestivalInterest,ConflictFlag,Result]:
    pre_delete.connect(private_record_deleted,sender=private_model,weak=False,dispatch_uid="purge-private-admin-"+private_model.__name__)
