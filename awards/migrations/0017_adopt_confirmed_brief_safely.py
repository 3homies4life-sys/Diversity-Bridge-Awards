from django.db import migrations


def adopt_confirmed_brief(apps, schema_editor):
    Edition=apps.get_model('awards','Edition')
    Nomination=apps.get_model('awards','Nomination')
    # Approval of the superseded creation-age policy does not approve a new
    # event-anchored policy. Preserve legacy columns for audit, disarm execution.
    Edition.objects.using(schema_editor.connection.alias).all().update(allow_uploads=False,retention_policy_confirmed=False,reminders_confirmed=False)
    for entry in Nomination.objects.using(schema_editor.connection.alias).filter(question_limits_snapshot=[]).iterator():
        Nomination.objects.using(schema_editor.connection.alias).filter(pk=entry.pk).update(question_limits_snapshot=[200 for question in entry.question_snapshot])
    # Legacy Festival sponsor rows, logos and evidence files are deliberately
    # untouched. Festival is no longer an available choice; staff must agree
    # reassignment rather than silently replacing or merging a contracted slot.


class Migration(migrations.Migration):
    dependencies=[('awards','0016_retire_festival_sponsor_option')]
    operations=[migrations.RunPython(adopt_confirmed_brief,migrations.RunPython.noop)]
