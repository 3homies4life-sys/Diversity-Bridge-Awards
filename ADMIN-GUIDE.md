# Organiser guide — local application

## Start and sign in

1. Double-click **Start Local App.cmd**, choose **1**. Keep its console open. It starts the local website and the email-capture worker; closing/stopping the launcher stops both.
2. For the first named organiser, choose **2** instead. Complete Django's normal interactive username/email/password prompts on this computer. No default password or account is shipped. Use a password manager and do not share credentials.
3. For everyday content changes, open **Edit website** in the footer. Choose a clearly named section, change its fields and select **Save and view page**. Check the public page shows the change. The editor's **Help** page explains the tasks. Authorised organisers use **Team sign-in** for private entries and email jobs; judges use it for their assigned-category area.

If the environment is missing, the launcher prints the exact Python/venv/install commands. Python 3.12+ is needed. Do not put the application or `var` folder in a publicly shared cloud drive. The launcher binds **127.0.0.1 only**.

## What local preview means

Dates, venue, nomination windows, reminder timing, live domain, retention policy and ticketing are not guessed. In local DEBUG preview, nominations can be entered while live dates remain blank. The visible preview banner is deliberate. Preview tokens expire after a development-only 30 days unless a response deadline is configured; this is not an approved live deadline. Production closes nominations unless configured open with valid nomination and response deadlines.

Default email transport is **capture**, not delivery. “Queued” is not “sent”. “Captured locally — not sent” means a private `.eml` file was saved on this computer. The application never advances a nomination to **Nominee emailed** merely because it captured a message. **Sent via SMTP** means the SMTP server accepted the message; it does not prove inbox delivery.

## Edit content without a developer

Use the friendly **Edit website** screens for public wording, contact/welcome, artwork, dates/venues/tickets, programme, awards/questions, partners and supporters. Dates can remain blank until confirmed. Changes are not saved automatically. Upload public logos as PNG or JPEG.

| To change… | Open… |
| --- | --- |
| A heading or award-object explanation | **Public wording** |
| Public email, phone, postal address, charity number, charity website or the five social profile links | **Contact & welcome** — these contact/social details are shared by About and the footer. Blank social links are hidden; valid phone numbers automatically become click-to-call links. |
| Any of the five award pictures, its alternative text or its visible description caption | **Public artwork** — full set, Story Stone three-quarter/front and Keystone three-quarter/front. Clear an uploaded image and save to restore the supplied concept image. |
| A public date, venue, access detail or approved ticket event ID | **Dates, venues & tickets** — keep booking off until approved. Changing the event ID does not create or verify a Luma event. |
| A category’s description, three questions or answer limits | **Awards & questions** — existing invitations keep their recorded questions and limits. |

Choose **Save changes** to save and stay in the form; **Save and view page** saves and opens the related public page. Errors mean no changes were saved: correct the highlighted fields and save again. Leaving without saving loses unsaved typing. There is no automatic save, revision history or one-click undo. Saves apply only to the installation being edited, not automatically to the separately hosted demonstration.

To remove a partner, open **Partners**, choose the existing partner, then **Delete partner** below the save controls. Check the exact name, edition and placement, then choose **Yes, delete this partner**, or **Cancel** to leave it unchanged. Confirmation removes that partner's public name/logo and makes its place available again; it does not delete the award, edition or other partners. There is no undo. This control requires active staff with both Sponsor change and Sponsor delete permission. `setup_roles` already includes `delete_sponsor` in the existing public-content role; this update adds no permissions and changes no private/organiser boundaries. Deletions record the actor and partner in the existing Django audit log. Logo files are cleaned only after database commit and only when no partner/supporter still references them.

Captions are editable descriptions, **not** an override of the separate **Design concept** and Story Stone **example wording** notices. These notices stay until real award photographs are approved and the presentation policy is deliberately updated. Public images require alternative text and are checked/re-encoded using the existing PNG/JPEG controls; never upload private material. The layout, safety notices, initial year setup and private organiser settings are not everyday editable content. Privacy wording still needs client approval and a separate controlled update.

Advanced administrator controls remain in `/manage/`:

- **Site contents**: headline, introduction, about copy, approved welcome/contact details, award-object concept and maker ethics text. Only one site record exists. Never invent a quote, charity number or telephone number.
- **Editions**: current year/label, approved deadlines, nominations-open flag, separate answer word limits, reminder approval and results publication stage. Keep unresolved dates blank. Public nomination uploads are not supported. To create another current edition, untick the old current edition before marking the new one current.
- **Categories**: description, order, audience/tags, three separately labelled judging-question fields, age/partnership condition, Story Stone or Keystone. Existing nominations retain the questions they were invited to answer; changing category questions affects new nominations, avoiding a moving target for existing drafts.
- **Events**: both dates/venues/access details, price label and ticket-provider identifier. Programme rows can be edited within each event. Times are indicative seed content, not confirmation of dates or final running orders.
- **Sponsors**: one Headline partner covering both days and nine Story Stone category slots. There is no separate Festival partner. Enter approved names/logos only; clearly fictional examples are for test installations. Empty slots remain available. Do not publish sponsorship prices. **Supporters** are open-ended. Logos accept validated JPEG/PNG, not SVG/code uploads.
- **Maker credits**: approve only supplied credits. Concept copy does not imply a commissioned maker or finished object.
- **Results**: choose the matching edition/category/nomination, enter an approved public name/summary and finalist or winner stage, then approve. A completed response plus separate publication consent is required. The edition's publication stage still controls visibility; pending shows no named results. A quote must be the exact permission-cleared beneficiary quote. Never create fictional winners.

`seed_content` is safe to rerun: it creates missing supplied content but **does not overwrite CMS edits**. It does not copy content into future editions automatically.

## Nomination workflow

1. Public nomination saves the record and queues nominator receipt, private nominee invitation and organiser notification. Duplicate refresh of the exact same submitted content does not create another entry/job.
2. `/staff/` lists records, supports search/edition/status filters and provides a private CSV export. CSV cells are guarded against formula injection. Exports contain personal data: keep them secure and delete them under the approved policy. Tokens and private file paths are not exported.
3. In an entry, inspect the nomination and saved response, download private files, review status and email jobs. Only finished responses can advance: **Form complete → Shortlisted → Finalist → Winner**. Safe backward review is supported. Finalist queues private news once; it does not publish results.
4. **Renew private invitation** rotates/revokes the old token and queues a new invitation. **Reopen response** also removes completed/judging eligibility and publication approval until the nominee completes again. Re-completion gets a fresh deduped receipt. No private URL is displayed on the public nomination confirmation.
5. **Withdraw publication permission only** removes public approval/consent without reopening a completed private entry.
6. Nominees may save drafts, complete or decline. The age category requires 16–25; partnership requires two different organisation/contact lines. Quote permission is distinct from optional publication permission and mandatory contact/accuracy acknowledgements. Decline revokes the link, excludes judging and queues only a polite reason-free note to the nominator.

## Email workbench

Open `/staff/outbox/`. The launcher worker checks every 15 seconds; **Process due queue now** runs one pass. Each job has a preview, state, attempts and, for captures, the actual private captured MIME text. Copy the nominee private URL from the invitation preview to exercise the local journey. Never forward these links.

- **Email templates** edit subject/body for each trigger. Supported simple placeholders are listed in the editor. Unknown placeholders/code are rejected. Pending messages use the current template at processing time.
- Each pending/failed job also has a plain-language recipient/subject/body editor. Blank overrides use the template; overrides are literal text for that job only. Keep the private link if overriding an invitation. Editing does not create another job.
- Failed sends back off and stop automatically after five attempts. Correct the template/transport, then **Queue retry** on the same failed job. Errors deliberately show exception class rather than credentials/private payloads. Captured/sent jobs cannot be edited or silently resent by changing transport.
- Reminders are **off until explicitly confirmed** with an agreed response deadline. The proposed timings are seven and two days before that deadline. The worker avoids duplicate reminders and excludes completed/declined entries. An overdue unfinished entry receives a polite nominator update without private details.
- Network SMTP can be ambiguous if a connection fails after acceptance. Stable Message-ID and database deduplication help, but this is not a claim of exactly-once external delivery. Review before manual retry.

## Judges and permissions

The first administrator creates named users in Users. `setup_roles` creates **Awards organisers**, **Awards content editors** and **Awards judges**. Organisers and content editors need Staff status and their assigned group. Content editors can update public content but cannot access private nominations, the outbox, user accounts or edition settings. Judges do **not** need Staff status or CMS permissions. Add their exact categories in **Judge assignments**. They see only completed eligible entries in those categories. Reporting a conflict removes their access to that entry. Judges cannot edit evidence/status, export the organiser dataset or read the outbox. No default/shared account is supplied.

## Evidence and deletion

Neither nomination form accepts file or photo uploads, even if an older installation had enabled uploads. The nominee can share **up to five evidence links** in their detailed response. Finalists' photographs are requested separately by email. Existing legacy files remain protected for controlled review and cleanup; their presence does not reopen uploads. Each answer shows its own word limit, with authoritative validation when submitted. The opening nomination has three short answers; the nominee completes the fuller four-question and category-specific response.

In an entry, verify a deletion request and tick the explicit irreversible-confirmation box. **Anonymise entry** removes names, contact details, token, response, private files, public results, conflict notes, related email payloads/captures and related personal admin log records. Only a non-identifying reference/category/status/date stub remains. Full Django admin deletion also removes linked private files and captures. Festival interests can be deleted in management; their associated email jobs/captures are removed too.

Automatic retention is **disabled** until **Retention policy confirmed** and the confirmed **Awards Night date** are set on an edition. It removes private nomination information **six calendar months after Awards Night**, not a number of days after submission. Only eligible, approved, consenting public shortlist/finalist/winner profiles are preserved in the archive. Explicit individual erasure can remove those too. Festival enquiries, exports and backups require their own agreed handling; they are not silently covered by the nomination rule. Keep backups protected and never publish `var`.

## Before public launch

Run option **4** for configuration blockers. Complete reliable hosting/backups, the domain, verified email sending and recipient tests, approved dates/windows, real users/assignments, privacy approval and a complete test-data walkthrough. Luma is the confirmed ticket provider; ordinary embedded booking needs no API key. Connect a test event for the showcase, then the approved real events. Edward gives final sign-off. Local tests and captured messages are not live-launch approval. Local edits do not automatically update the separate hosted demonstration or change its credentials.
