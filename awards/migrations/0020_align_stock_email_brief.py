"""Align only exact shipped stock with the supplied pp5–6 email draft.

Any subject/body edit preserves the whole CMS record; never reactivate a template.
Literal snapshots keep future changes to mailing.py out of historical migrations.
"""
from django.db import migrations

OLD_EMAILS = {
    'finalist_news': ('Private finalist news — {site_name}', 'Hello {nominee_name}. You are a finalist in {category}. This is private news before the public announcement. {festival_showcase_details} Organisers will contact you with confirmed arrangements; no dates are implied by this message.'),
    'nominee_invitation': ('You have been nominated — {site_name}', 'Hello {nominee_name}, you have been nominated for {category}. {nominator_attribution} Your data is used only to administer the awards. Read the privacy notice on the site. This private link lets you save, complete or decline: {private_url} . Deadline: {deadline}. Do not forward this link.'),
    'nominator_receipt': ('Nomination saved — {site_name}', 'Thank you. Nomination {reference} for {nominee_name} in {category} has been saved. An invitation is queued separately; this is not confirmation of delivery.'),
}
NEW_EMAILS = {
    'finalist_news': ('Private finalist news — {site_name}', 'Hello {nominee_name}. You are a finalist in {category}. This is private news before the public announcement. {festival_showcase_details} Organisers will contact you with confirmed arrangements; no dates are implied by this message. We would also like to request a photo from you. Please reply to this email to arrange this; the nominee form does not accept uploads.'),
    'nominee_invitation': ("You've been nominated for a Diversity Bridge Award — {site_name}", "Hello {nominee_name},\n\nYou have been nominated for {category} at the Diversity Bridge Awards. {nominator_attribution}\n\nThe awards celebrate people and organisations across Scotland making change you can see in racial equity, inclusion, representation and community wellbeing.\n\nTo be considered, tell us more about your work using your private nominee form. You can save your answers and come back, then complete the form when you are ready.\n\nComplete my nominee form: {private_url}\nDeadline: {deadline}\n\nRather not be considered? Use the same link to decline and we'll let the nominator know politely, without sharing any detail.\n\nYour data is used only to administer the awards. Read the privacy notice on the site. Do not forward this link.\n\nDiversity Bridge, Aberdeen\nbridgebuilders@diversitybridge.org.uk"),
    'nominator_receipt': ('Nomination saved — {site_name}', 'Thank you. Nomination {reference} for {nominee_name} in {category} has been saved. We will contact the nominee with a private invitation to complete their own form. The nomination becomes a judged entry only once they complete that form. An invitation is queued separately; this is not confirmation of delivery.'),
}


def align_stock_emails(apps, schema_editor):
    templates = apps.get_model('awards', 'EmailTemplate').objects.using(schema_editor.connection.alias)
    for key, (subject, body) in OLD_EMAILS.items():
        new_subject, new_body = NEW_EMAILS[key]
        templates.filter(key=key, subject=subject, body=body).update(subject=new_subject, body=new_body)


class Migration(migrations.Migration):
    dependencies = [('awards', '0019_editor_public_contact')]
    # Do not undo later editorial changes if the schema is rolled back.
    operations = [migrations.RunPython(align_stock_emails, migrations.RunPython.noop)]
