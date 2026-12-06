# Offline recovery — V5 SQLite and local private storage

## Scope and non-negotiable prerequisites

This is a **Windows/local-filesystem offline maintenance workflow**, exercised against synthetic file-backed Django data. It is not an online snapshot service, a deployment approval, or proof of hosting/offsite recovery. No live preview data was backed up or changed by the drill.

**Stop/quiesce every web process, outbox worker, scheduler, administrative shell and other database/file writer for the ENTIRE backup and restore/cutover window.** Drain in-flight requests and verify process/service state using the actual host's service manager. Prevent automatic restart and new requests. `--offline-maintenance-confirmed` merely records the operator's assertion; it neither stops services nor acquires a database/filesystem-wide snapshot lock. Do not pass it while services are running. Hashes cannot establish online database/filesystem consistency.

Use a local Windows filesystem with tested hard-link and directory-rename support, sufficient free space and an operator-only parent directory. Restore deliberately fails closed on other operating systems: POSIX `rename` can replace an existing empty directory, unlike Windows. Port/test an exclusive directory-publication primitive before using another platform. Network/cloud filesystem behaviour and power-failure durability are not certified here.

Backups contain personal data, password hashes, sessions, private attachments, CMS artwork and email captures/payloads. **These ZIP files are NOT encrypted.** Set restrictive Windows ACLs on source, archive and restore parents BEFORE use; `chmod` is not a Windows ACL editor. Use approved encrypted volumes/backup storage and independently managed credentials. Keep archives **outside application releases, public web roots and shared evidence folders**. Never use these instructions against the running V5 preview at port 8776.

## Maintained entry points

- `awards/recovery.py`: standard-library CLI/library, with no Django settings initialisation or dependency on a running app.
- `bridge/recovery_settings.py`: explicitly selected recovery runtime; requires host-provided `DJANGO_SECRET_KEY` and external `RECOVERY_VAR_DIR`, redirects SQLite/private/captures/static root, and forces **capture-only** mail even if the inherited environment says SMTP. All existing production host/HTTPS/security validation remains in force. The normal preview launcher does not select this module.
- `awards/tests/test_recovery.py`: isolated safety/round-trip tests, including the real Django drill.
- `../04 - Tests and Evidence/recovery_drill.py`: synthetic fixture/CLI restore/independent verification runner.

No existing models, migrations, workflow/authentication/security services, frontend files or normal runtime were changed.

## What is and is not included

Included: `db.sqlite3`, every regular file below `private/` (including CMS art/logos and any staging files), and `captures/`. A versioned manifest records exact file names, sizes and SHA-256. Empty directories are recreated lazily by Django. Source secrets, `.local-secret`, environment configuration, source code, venv and generated `staticfiles/` are not included. Preserve the matching reviewed source/migrations/dependency versions separately and regenerate collected static assets.

Unknown top-level runtime files and SQLite journal/WAL/SHM sidecars are refused rather than silently omitted. Investigate unknown files. After all writers have stopped, have a qualified operator recover/checkpoint SQLite and close it cleanly if sidecars remain. **Do not delete journal/WAL files to bypass refusal**; they may hold committed data. The utility does not automatically mutate/checkpoint the source database.

Before publication, source SQLite integrity/foreign keys and known file-field/capture references are checked. Restore requires an exact manifest/member set, safe portable paths, no duplicate/case-colliding members, regular files only, matching hashes/sizes and healthy SQLite/foreign keys/referenced files. Traversal, symlinks/junctions, source hard links, corrupt/missing/tampered payloads and existing output paths are refused. Limits: manifest 8 MiB, individual payload 16 GiB, total payload 64 GiB; this is a bounded small local-runtime tool, not a large-dataset backup platform.

SHA-256 detects accidental corruption or changes not accompanied by a changed manifest; **it does not authenticate an archive against a malicious party able to replace the archive and manifest together**. Retain trusted checksums/access-controlled backup catalogue and/or an approved authenticated encrypted backup system separately. Only restore operator-trusted archives.

## Backup during an approved maintenance outage

Run from `03 - Website` in Windows bash. Replace placeholders with absolute native paths (`C:/...`); choose a NEW unique archive file, outside the release and source runtime. These are operator examples, not claims of a production backup already taken.

```bash
.venv/Scripts/python.exe -m awards.recovery backup \
  --source 'C:/protected/runtime/var' \
  --archive 'D:/protected-backups/unique-maintenance-snapshot.zip' \
  --offline-maintenance-confirmed
```

The utility writes a private temporary archive in the target parent, closes/fsyncs it and publishes with an exclusive hard link. An existing archive is never replaced. On failure, investigate; no partially written final archive is intentionally published. Keep source writers stopped until the command finishes. Record the approved source release, maintenance time, host/service stop verification, archive checksum, backup location and custodian in the protected operational record—not private tokens or message contents. Test a restore before treating a new backup arrangement as accepted.

## Restore into a NEW runtime, never over the original

Keep all writers stopped. Preserve the original runtime untouched for investigation/rollback. Choose an absent directory under an access-controlled parent outside releases. Even an existing **empty** destination is refused.

```bash
.venv/Scripts/python.exe -m awards.recovery restore \
  --archive 'D:/protected-backups/unique-maintenance-snapshot.zip' \
  --destination 'C:/protected/recovery/new-runtime' \
  --offline-maintenance-confirmed
```

Files are extracted into a tool-owned sibling staging directory, validated there, then published by same-filesystem Windows directory rename. Validation/I/O failures discard only that tool-owned staging area; the utility never recursively deletes the requested destination or original runtime. Existing/racing output paths are refused by exclusive publication. Protect parent directories from concurrent or hostile filesystem writers; path checks are not a sandbox against an administrator racing filesystem mutations. A terminated process may leave a `.recovery-*` staging directory: an operator must verify its ownership/path before removing it. The tool does not claim a power-loss/remote-filesystem transaction.

### Start a restored runtime for inspection, not automatic mail/retention processing

Load `DJANGO_SECRET_KEY` securely from the host's secret manager (do not put its value in source, documentation, logs or ordinary shell history). Set the usual production host/HTTPS/public-origin environment from `DEPLOYMENT.md`; do not weaken it to make a restored server appear healthy.

```bash
export RECOVERY_VAR_DIR='C:/protected/recovery/new-runtime'
.venv/Scripts/python.exe manage.py check --settings=bridge.recovery_settings
.venv/Scripts/python.exe manage.py showmigrations --plan --settings=bridge.recovery_settings
```

For a local synthetic inspection only, with local debug/host settings and an unused loopback port (NOT the existing preview port):

```bash
.venv/Scripts/python.exe manage.py runserver 127.0.0.1:8788 --noreload --settings=bridge.recovery_settings
```

For actual hosting, use the approved WSGI/service configuration with `DJANGO_SETTINGS_MODULE=bridge.recovery_settings` and the external runtime environment. Do not use `Start Local App.cmd`, copy restored files into live `var`, select an old database by accident, or start the worker during inspection. This module permanently forces capture; SMTP re-enablement requires a separately reviewed deployment settings decision, not just changing `EMAIL_TRANSPORT`.

Verify database rows/relationships, CMS pages, health, attachment bytes and organiser/judge/unauthorised access. Verify the selected SQLite and media/capture paths before any write. Inspect migration compatibility against the backed-up release before applying migrations to a restored copy. No schema change is required by this workflow.

## Recovery boundaries that require explicit operator decisions

- **Secrets and sessions:** `.local-secret` and production keys are excluded. Restore the approved host-managed key only under the authorised key policy, or rotate deliberately. Django session signatures/auth hashes and other signed state can be invalidated by key rotation; require fresh login and explicitly consider clearing restored sessions. Existing restored sessions may otherwise become valid again. The app's private nominee tokens are stored as digests and their URLs may exist in queued/captured mail: key rotation alone does NOT revoke those capabilities. Review/revoke/renew them through existing authorised workflow as required.
- **Email replay:** The drill verifies current sent/captured/processing fixtures are not picked up by an ordinary worker pass, and demonstrates that a restored queued job IS processed (capture only). No real SMTP was sent. Captures remain not-sent. Keep workers stopped and outbound mail disabled pending review of queued/failed jobs, processing jobs, SMTP acceptance/provider logs and messages delivered after the snapshot. Restoring an earlier queued/failed job can resend a message already delivered after that snapshot; dedupe keys and Message-ID do not solve that. Never bulk-reset sent/captured/processing rows or promise exactly-once delivery. Investigate ambiguous acceptance and stuck processing manually.
- **Deletion/retention:** Recovery rolls back anonymisation, deletions, opt-outs, deadline/result changes and retention that occurred after the snapshot. Reapply the separately maintained approved deletion/consent ledger before granting access or restarting workers. Worker startup may immediately run retention/reminder/orphan reconciliation using current time. Review approved retention timing and pending deletions first. Backup copies themselves require a separate expiry/deletion policy.
- **Cutover/rollback:** After inspection and authorised acceptance, the host operator changes the service's explicit runtime path, rebuilds static assets, verifies ACLs/HTTPS and records the cutover. Keep the original service disabled. If inspection fails, keep services stopped and investigate; do not overwrite either runtime. Restart web traffic and only later the reviewed worker under a written recovery decision. No automated cutover is supplied or exercised against the live preview.
- **External gates:** encryption/key recovery, backup ACL review, retention schedule, capacity/RPO/RTO, offsite separation, immutable storage/catalogue authentication, approved deletion ledger, actual host/service restore, SMTP reconciliation and human/client accessibility acceptance remain external operational gates. Local tests do not certify them.

## Reproduce synthetic proof (no tests with people)

The drill uses three unusable-password synthetic accounts, one edition/category/nomination/completed response, assigned judge, protected PDF bytes, edited CMS and synthetic sent/captured/queued/processing outbox states. Seed and verify run in fresh processes with the maintained recovery settings. It backs up via the actual CLI, restores separately, hashes every payload before application writes, joins restored SQL rows independently, requests real Django health/content/evidence views with existing middleware, and performs one explicit capture-only worker pass. Test-client authorisation is automated fixture testing, not human acceptance or a full browser/production-service test.

For this task, private artifacts are restricted to the active profile scratch area; set `TMPDIR` explicitly because the native Python process may inherit Windows system TEMP instead:

```bash
TMPDIR='C:/Users/Josh/AppData/Local/hermes/profiles/diversity-bridge/cache/scratch' \
.venv/Scripts/python.exe '../04 - Tests and Evidence/recovery_drill.py' \
  --work-root 'C:/Users/Josh/AppData/Local/hermes/profiles/diversity-bridge/cache/scratch' \
  --proof 'C:/protected-evidence/new-redacted-recovery-proof.json'

.venv/Scripts/python.exe manage.py test awards.tests.test_recovery -v 2
```

The proof filename must not already exist. It records exact commands, return codes, paths, file hashes and boolean outcomes without cookies, passwords or private URLs. DB/archive/captures remain outside shareable sources. Scratch artifacts are temporary and subject to cache pruning; they are NOT routine operational backup storage. Evidence retained alongside the project: `recovery_*_red.log`, `recovery_*_green.log`, `recovery_final_tests.log`, and `recovery_drill_frozen_proof.json`. Parent integration/final browser/independent review remains a separate gate.

## Source-only release exclusions and local setup checklist

Package reviewed source/docs/tests and sanitised `recovery_*.log`, proof JSON and `recovery_drill.py` only. Exclude these at every depth (including any copied or renamed runtime):

```text
var/**
.venv/**
__pycache__/**
*.pyc
*.sqlite3
*.sqlite3-*
*.sqlite3.*
*.db
*.eml
.local-secret
.env
.env.*
private/**
captures/**
staticfiles/**
.recovery-*/**
recovery-test-*/**
recovery-drill-*/**
```

Exclude backup/snapshot ZIP archives and every path recorded under the proof's `paths.private_artifacts`, `paths.source`, `paths.restored` and `paths.archive`. Those artifacts were generated only under the active profile scratch directory, not this project. Do not copy them into the release. Exclude raw cookie/session exports, credentials and private-link-bearing debug/request logs. Do not exclude the maintained `awards/recovery.py` or sanitised proof merely because their names contain recovery.

Local setup remains: confirm filesystem/ACLs and free space; agree outage/service-stop verification; securely supply the recovery key and external runtime; reproduce the synthetic drill; review redacted proof and all tests; preserve backups only in approved encrypted storage with expiry and offsite/key-recovery decisions. No real email/ticket accounts are configured, no public deployment was performed, and actual hosting backups remain unconfigured/unaccepted.
