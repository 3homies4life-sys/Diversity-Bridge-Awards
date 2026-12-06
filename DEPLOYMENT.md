# Deployment and security handover

This is a verified local application, **not a live deployment or client launch approval**. `Start Local App.cmd` / `launch_local.py` use Django's development server, loopback-only. Do not expose that server publicly.

## Reproduce local verification

From this folder (Windows bash; use this venv, not a missing python3 alias):

```text
.venv/Scripts/python.exe manage.py migrate --noinput
.venv/Scripts/python.exe manage.py seed_content
.venv/Scripts/python.exe manage.py setup_roles
.venv/Scripts/python.exe manage.py test awards.tests -v 2
.venv/Scripts/python.exe manage.py makemigrations --check --dry-run
.venv/Scripts/python.exe launch_local.py --check
.venv/Scripts/python.exe launch_local.py --smoke --no-browser --port 8766
```

The smoke flag starts both real processes, requests HTTP `/health/`, then terminates/waits for both. `--check` intentionally reports unresolved live decisions without pretending the app is live. `manage.py launch_check --strict` exits non-zero when configuration blockers remain.

Tests use a separate Django test database, synthetic accounts/addresses/passwords and temporary private/capture storage. Most backend slices isolate the shared base while the frontend is written concurrently; `test_integration.py` additionally renders the actual shared base/public/internal templates. A real loopback-only synthetic SMTP server verifies SMTP transport without an external account or recipient. No test account is written into the normal local database.

## Production environment

Supply these through the deployment's secret/environment manager. The app does not parse a committed `.env` file. Never put credentials in source, ordinary chat, exported evidence, or this guide.

| Variable | Production meaning |
|---|---|
| `DJANGO_DEBUG=0` | Mandatory. No local nomination-window fallback. |
| `DJANGO_SECRET_KEY` | Cryptographically generated secret; mandatory, no shipped default. Rotate with a session/token policy. |
| `DJANGO_ALLOWED_HOSTS` | Explicit comma-separated approved hostnames; wildcard rejected. |
| `PUBLIC_BASE_URL` | Approved HTTPS origin, no credentials/path/query; used in private email URLs. |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Explicit HTTPS origins if the deployment needs additional trusted cross-origin form origins. Same-origin is the default. |
| `EMAIL_TRANSPORT` | `capture` is the safe default; set `smtp` only after authorised sender/recipient/account checks. Captures are not sent. |
| `SMTP_HOST`, `SMTP_PORT` | Approved server and port (default 587). |
| `SMTP_USER`, `SMTP_PASSWORD` | SMTP credentials from the deployment secret store. |
| `SMTP_TLS=1` | STARTTLS; enabled by default. |
| `SMTP_SSL=1` | Implicit TLS if provider requires it; then set `SMTP_TLS=0`. Do not enable both. Production rejects unencrypted SMTP. |
| `DEFAULT_FROM_EMAIL` | Approved, verified Diversity Bridge sender. |
| `ORGANISER_EMAIL` | Approved real notification mailbox; none is guessed in production. |

Production import fails without a secret, explicit hosts or an HTTPS public origin. Secure cookies, HTTPS redirect, one-year HSTS (including subdomains/preload), MIME sniffing protection, frame-deny and secure referrer policy are enabled. Confirm ownership/TLS for subdomains before deploying HSTS. The app does not blindly trust forwarded-proto or forwarded-IP headers; configure a controlled HTTPS reverse-proxy/WSGI arrangement before making changes. HTTPS redirect requires the app to recognise HTTPS; do not disable it merely to hide a proxy misconfiguration.

Deploy `bridge.wsgi:application` behind a supported WSGI application server and HTTPS reverse proxy. Select the host/server with the client; the local launcher is not a production service manager. Run migrations, seed, roles and `collectstatic --noinput` with the production environment. Serve **only `STATIC_ROOT`** publicly. Do not mount `var`, `MEDIA_ROOT`, SQLite, captures, logs, secrets or the project directory as a web root. Public logos are delivered through their explicit safe-image route; evidence uses protected attachment-only routes.

Run one managed `manage.py process_outbox --loop` worker (restart/logging supervision) or schedule single `process_outbox` passes. It processes bounded batches, SMTP/capture outcomes, retries, configured reminders, confirmed retention and expired hashed rate buckets. Database transactions prevent normal competing workers processing the same job simultaneously, but SQLite is intended for modest local/small-site volume. Load-test expected traffic and choose a production DB/queue policy before a busy live launch; this handover does not claim a scaling certification.

Run `manage.py createsuperuser` securely on the host. Do not copy demo credentials or a populated browser-test DB. Assign named staff/judges with least privilege as documented in ADMIN-GUIDE.md. Protect the host account and the `var` directory with filesystem ACLs; SQLite and capture/private-file data are not encrypted by this application. Use encrypted disks/backups, access logs that do not record private tokens, tested recovery and an agreed backup expiry/deletion policy. Private URLs may otherwise appear in generic reverse-proxy/development access logs: redact `/nominee/<token>/...` at the deployment logging layer.

## Email guarantees and boundaries

- DB dedupe keys cover save/refresh, reminders per deadline, each response submission version and finalist news. The stable SMTP Message-ID supports investigations; it cannot force recipient-side deduplication.
- SMTP send means server acceptance only. Network failure after acceptance may be ambiguous; review before manual retry. This is not exactly-once external delivery.
- Worker failures store only exception class and a generic safe explanation, not credentials/message content.
- Captures/queued payloads include private URLs and personal data. They are organiser-only in the UI, reside under `var`, and are removed with the associated records.
- Template edits affect pending jobs; captured/sent jobs remain immutable and are not silently replayed when changing transport.
- Live email needs verified sender, SPF, DKIM, DMARC, unsubscribe/contact/privacy language appropriate to transactional nominations and a real end-to-end mailbox test.

## File and ticket boundaries

Uploads are disabled in the seed. Implemented controls: server-side combined count, file-size bounds, extension/content checks, image pixel bounds/re-encoding, random storage names and protected forced-attachment downloads with sandbox/nosniff/no-store. PDF structural magic checks are not a complete PDF parser or malware scanner. Approve live file types/sizes/scanning and retention before enabling uploads. No uploaded file is fetched or executed by the server. Evidence links are validated HTTP/HTTPS and are not fetched server-side.

Luma/Eventbrite identifiers are allowlisted/validated and used only in fixed provider origins. No iframe or live booking claim appears until provider/id/open-sale are configured. Synthetic IDs in tests are fixtures, not commissioned live events. Confirm the actual provider account's supported embed mode, external fallback, booking/payment/refund confirmation, mobile/keyboard access, privacy and cookie policy in a live acceptance test. No attendee/payment database is implemented here; providers own those workflows. Nomination data is not sent to them.

## Review-fix transaction and storage boundaries

Existing Outbox instances deliberately reject `save()` (including stale Django ModelForm saves). Internal callers must use `edit_outbox(pk, changes)` / `retry_outbox(pk)`; only recipient/message overrides may be edited, and only current queued/failed rows with a live parent. The worker claims and finishes jobs with conditional, field-only updates. Parent/job lock order coordinates the worker with anonymisation; no stale instance is inserted to replace a deleted job. Admin edits use the same service. Completed responses cancel pending unfinished reminders; the worker rechecks current token/deadline/unfinished eligibility and finalist/completed state immediately before capture/SMTP. Backward finalist review and reopening cancel pending private finalist news. Publication consent is still optional and independent of private finalist notifications.

`save_response(..., token=...)` and `decline_entry(..., token=...)` require the presented capability, not just a previously loaded nomination. They acquire a fresh nomination and edition, then revalidate digest, revocation, expiry and the current approved deadline inside the mutation transaction. The combined retained-file/new-file/link count is checked there before response changes or storage writes. Image encoding uses a byte-bounded output buffer as well as the original upload-size check.

Uploads use this application's local filesystem storage. A random file is written under private `.staging/entries/<id>/`, flushed/fsynced and atomically moved to `entries/<id>/` before its Evidence row is inserted. A service failure removes its new files. Existing removed/replaced files are only unlinked after database commit, so rollback preserves the old evidence. Cleanup callbacks are robust: a transient unlink error cannot remove a newly committed upload; the orphan reconciler retries cleanup later. Anonymisation removes the complete nomination directory and staging directory after commit, including untracked files. Filesystem ACL/storage failures still require operator investigation; no application can promise erasure from inaccessible disks or backups.

An outer caller may roll back after a successful service return, or the process can terminate between storage publication and SQL commit. Those cases can leave *unreferenced* files, not publicly served Evidence rows. `process_outbox` now reconciles aged orphan uploads on every pass, independent of opt-in personal-data retention. Manual command:

```text
.venv/Scripts/python.exe manage.py reconcile_private_uploads
```

The default grace period is one hour. Reconciliation checks current live Evidence references under a nomination write fence, preserves referenced files, and removes aged unreferenced final/staging files. It only scans private entry namespaces, never public logos. `--min-age-seconds 0` is for quiescent maintenance/tests, not ordinary live operation. A crash during reconciliation is safe to rerun; missing files are not re-created. Changing to remote/cloud storage requires a corresponding staging/atomic-publication/reconciliation adapter and tests, not merely a settings change.

SQLite does **not** implement `select_for_update()` row locks. Nomination mutations/reconciliation therefore also use a real no-op UPDATE write fence; competing mutations cannot both append based on an old evidence count. The executed two-connection SQLite test persisted five files, with one save and one SQLite lock rejection. This is fail-closed integrity, **not** a claim of smooth concurrent availability: SQLite can raise `OperationalError` under contention and callers/operators must retry appropriately. Do not automatically retry an ambiguous SMTP operation. Use one supervised local worker; validate row locking, deadlocks, timeouts, competing edits/deletions and worker traffic against the chosen deployed database before live approval. No deployed database has been configured or concurrency-certified here.

SMTP and the database/filesystem cannot participate in one atomic delivery transaction. A server may accept email before a timeout, process death or database rollback. Retry can then send a duplicate; stable Message-ID/dedupe keys do not prove exactly-once inbox delivery. A later decline/deletion cannot recall mail already accepted by SMTP. Captured mail remains explicitly not sent.

The explicit `NOMINATION_ANONYMISATION` dictionary in `awards/services.py` is the identity-erasure list; extend it whenever a new identity-bearing nomination field is introduced.

## Outstanding live gates

Approved domain/hosting/TLS; both dates/venues/access; ticket provider/event IDs and prices/capacity in that platform; nomination/response windows and reminder timing; answer/file policies; privacy/legal basis and retention/backups; sender/authentication/delivery; actual organisers/judges; welcome/phone/charity number and content permissions; maker/commission/sponsor/result approvals; client-operated journey and WCAG 2.2 AA acceptance. Keep unapproved values blank/explicit and retain no fictional records. Check `manage.py launch_check` for the current configuration findings.
