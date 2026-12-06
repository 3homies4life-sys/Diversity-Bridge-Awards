"""Upgrade only exact, uncustomised shipped messages; never overwrite CMS copy."""
from django.db import migrations

OLD_EMAILS = {
    'response_receipt': ('Response saved — {site_name}', 'Thank you {nominee_name}. Your completed response {reference} is saved and eligible for judging. Publication consent is separate from taking part.'),
    'finalist_news': ('Private finalist news — {site_name}', 'Hello {nominee_name}. You are a finalist in {category}. This is private news before the public announcement. Organisers will contact you with confirmed arrangements; no dates are implied by this message.'),
}
NEW_EMAILS = {
    'response_receipt': 'Thank you {nominee_name}. Your completed response {reference} is saved and eligible for judging. {judging_timing} Publication consent is separate from taking part.',
    'finalist_news': 'Hello {nominee_name}. You are a finalist in {category}. This is private news before the public announcement. {festival_showcase_details} Organisers will contact you with confirmed arrangements; no dates are implied by this message.',
}


def upgrade_stock_email_details(apps, schema_editor):
    templates = apps.get_model('awards', 'EmailTemplate').objects.using(schema_editor.connection.alias)
    for key, (subject, body) in OLD_EMAILS.items():
        templates.filter(key=key, subject=subject, body=body).update(body=NEW_EMAILS[key])
    # The new clothing field is for Awards Night; no Festival clothing rule is inferred.
    apps.get_model('awards', 'Event').objects.using(schema_editor.connection.alias).filter(kind='festival', dress_code='black tie, or your own tradition’s finest. Kilts, agbada, saris and gele all welcome.').update(dress_code='')


class Migration(migrations.Migration):
    dependencies = [('awards', '0009_brief_content_fields')]
    operations = [migrations.RunPython(upgrade_stock_email_details, migrations.RunPython.noop)]
