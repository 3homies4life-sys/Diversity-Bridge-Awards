import string
from django.core.exceptions import ValidationError
PENDING_JUDGING_TIMING = "Judging timing is still to be confirmed. Organisers will share the approved schedule."
PENDING_FESTIVAL_SHOWCASE = "Festival showcase arrangements are still to be confirmed. Organisers will share the approved details privately."
DEFAULT_EMAILS = {
"overdue_note": ("Nomination update — {site_name}", "Thank you for nominating {nominee_name}. The response deadline has passed and the entry will not go forward this time. Thank you for supporting the awards."),
"nominator_receipt": ("Nomination saved — {site_name}", "Thank you. Nomination {reference} for {nominee_name} in {category} has been saved. We will contact the nominee with a private invitation to complete their own form. The nomination becomes a judged entry only once they complete that form. An invitation is queued separately; this is not confirmation of delivery."),
"nominee_invitation": ("You've been nominated for a Diversity Bridge Award — {site_name}", "Hello {nominee_name},\n\nYou have been nominated for {category} at the Diversity Bridge Awards. {nominator_attribution}\n\nThe awards celebrate people and organisations across Scotland making change you can see in racial equity, inclusion, representation and community wellbeing.\n\nTo be considered, tell us more about your work using your private nominee form. You can save your answers and come back, then complete the form when you are ready.\n\nComplete my nominee form: {private_url}\nDeadline: {deadline}\n\nRather not be considered? Use the same link to decline and we'll let the nominator know politely, without sharing any detail.\n\nYour data is used only to administer the awards. Read the privacy notice on the site. Do not forward this link.\n\nDiversity Bridge, Aberdeen\nbridgebuilders@diversitybridge.org.uk"),
"organiser_nomination": ("New nomination {reference}", "A new nomination has been saved. Review it in the protected organiser dashboard."),
"reminder": ("Your nominee response — {site_name}", "Hello {nominee_name}, your response for {category} remains unfinished. Complete, save or decline at {private_url} before {deadline}."),
"response_receipt": ("Response saved — {site_name}", "Thank you {nominee_name}. Your completed response {reference} is saved and eligible for judging. {judging_timing} Publication consent is separate from taking part."),
"organiser_complete": ("Completed response {reference}", "A nominee response has been completed. Review it in the protected organiser dashboard."),
"decline_note": ("Nomination update — {site_name}", "Thank you for nominating {nominee_name}. They have chosen not to take part this time. We respect their decision and do not share a reason."),
"organiser_decline": ("Declined nomination {reference}", "A nominee has declined to take part. No reason is requested."),
"finalist_news": ("Private finalist news — {site_name}", "Hello {nominee_name}. You are a finalist in {category}. This is private news before the public announcement. {festival_showcase_details} Organisers will contact you with confirmed arrangements; no dates are implied by this message. We would also like to request a photo from you. Please reply to this email to arrange this; the nominee form does not accept uploads."),
"festival_receipt": ("Festival interest saved — {site_name}", "Thank you {group_name}. Your interest reference {reference} is saved. This is not a confirmed programme place. The team will contact you about arrangements."),
"organiser_festival": ("Festival interest {reference}", "A group has registered festival interest. Review it in the protected organiser dashboard.")}
ALLOWED = {"nominee_name","category","private_url","deadline","nominator_attribution","reference","group_name","site_name","judging_timing","festival_showcase_details"}
def render_email(template,context):
    values = {k:str(context.get(k,"")) for k in ALLOWED}
    values["judging_timing"] = str(context.get("judging_timing") or "").strip() or PENDING_JUDGING_TIMING
    values["festival_showcase_details"] = str(context.get("festival_showcase_details") or "").strip() or PENDING_FESTIVAL_SHOWCASE
    for text in (template.subject,template.body):
        for _,field,spec,conversion in string.Formatter().parse(text):
            if field is not None and (field not in ALLOWED or spec or conversion):
                raise ValueError("Use only the documented simple email placeholders.")
    subject = template.subject.format_map(values)
    if "\r" in subject or "\n" in subject:
        raise ValueError("Email subject must be one line.")
    return subject,template.body.format_map(values)
