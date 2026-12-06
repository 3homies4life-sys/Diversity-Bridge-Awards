"""Reproducible synthetic recovery drill. No live DB, external mail or people.

Run with the app venv. Private fixtures/archives stay below --work-root, which
must be inside the active task scratch directory. Only redacted checks go to
--proof. The seed and verify phases execute in independent Django processes.
"""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
CANDIDATES = (HERE.parents[1], HERE.parent / '03 - Website', HERE.parents[1] / '02 - Website')
APP = next((candidate for candidate in CANDIDATES if (candidate / 'manage.py').is_file() and (candidate / 'awards/recovery.py').is_file()), None)
if APP is None:
    raise RuntimeError('Recovery drill needs the supplied Website beside its technical QA folder or the original V5 layout.')
sys.path.insert(0, str(APP))


def configure(runtime):
    # Use the maintained opt-in runtime module in a fresh process, not overrides
    # layered over an already-open connection to the normal preview database.
    os.environ['DJANGO_SECRET_KEY'] = secrets.token_urlsafe(64)
    os.environ['DJANGO_DEBUG'] = '1'
    os.environ['DJANGO_ALLOWED_HOSTS'] = 'testserver,localhost'
    os.environ['DJANGO_SETTINGS_MODULE'] = 'bridge.recovery_settings'
    os.environ['RECOVERY_VAR_DIR'] = str(runtime)
    import django
    django.setup()


def seed(runtime):
    (runtime / 'db.sqlite3').touch(exist_ok=False)
    configure(runtime)
    from django.core.management import call_command
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Group
    from django.utils import timezone
    from awards.models import Edition, Category, SiteContent, Nomination, NomineeResponse, Evidence, JudgeAssignment, Outbox, EmailTemplate
    call_command('migrate', verbosity=0, interactive=False)
    call_command('setup_roles', verbosity=0)
    organiser = get_user_model().objects.create(username='recovery-organiser', is_staff=True)
    organiser.set_unusable_password(); organiser.save()
    organiser.groups.add(Group.objects.get(name='Awards organisers'))
    judge = get_user_model().objects.create(username='recovery-judge')
    judge.set_unusable_password(); judge.save()
    outsider = get_user_model().objects.create(username='recovery-outsider')
    outsider.set_unusable_password(); outsider.save()
    edition = Edition.objects.create(slug='synthetic-recovery', label='Synthetic recovery edition')
    category = Category.objects.create(edition=edition, slug='synthetic-category', name='Synthetic recovery category', judging_questions=['One?', 'Two?', 'Three?'])
    SiteContent.objects.create(brand_name='Synthetic recovery bridge', hero_title='Recovered editable CMS marker')
    entry = Nomination.objects.create(edition=edition, category=category, nominee_name='Synthetic recovery nominee', nominee_email='recovery@example.test', nominator_name='Synthetic nominator', nominator_email='nominator@example.test', status='complete', fingerprint=secrets.token_hex(32), token_expires_at=timezone.now(), question_snapshot=category.judging_questions)
    NomineeResponse.objects.create(nomination=entry, answers={'impact': 'Synthetic restored answer'}, category_answers=['A', 'B', 'C'], completed_at=timezone.now(), submission_version=1)
    JudgeAssignment.objects.create(judge=judge, category=category)
    name = f'entries/{entry.pk}/synthetic.pdf'
    path = runtime / 'private' / name
    path.parent.mkdir(parents=True)
    path.write_bytes(b'%PDF-1.4\nSynthetic recovery evidence only\n%%EOF')
    Evidence.objects.create(nomination=entry, file=name, original_name='synthetic.pdf', content_type='application/pdf')
    EmailTemplate.objects.create(key='organiser_nomination', subject='Synthetic fixture', body='Synthetic recovery only')
    captures = runtime / 'captures'
    captures.mkdir()
    for state in ['sent', 'captured', 'queued', 'processing']:
        job = Outbox.objects.create(nomination=entry, kind='organiser_nomination', recipient='recovery@example.test', dedupe_key='synthetic-' + state, state=state, attempts=1 if state != 'queued' else 0, capture_path='outbox-2.eml' if state == 'captured' else '')
        if state == 'captured':
            (captures / job.capture_path).write_bytes(b'Subject: Synthetic captured not sent\n\nSynthetic only')
    from django.db import connections
    connections.close_all()
    print(json.dumps({'seeded': True}))


def verify(runtime):
    configure(runtime)
    from django.contrib.auth import get_user_model
    from django.test import Client
    from awards.models import Nomination, JudgeAssignment, Outbox, Evidence, SiteContent
    from awards.services import process_outbox
    entry = Nomination.objects.select_related('edition', 'category', 'response').get()
    evidence = Evidence.objects.get()
    checks = {}
    checks['restored_relationships'] = (entry.edition.slug == 'synthetic-recovery' and entry.category.edition_id == entry.edition_id and entry.response.answers == {'impact': 'Synthetic restored answer'} and evidence.nomination_id == entry.pk and JudgeAssignment.objects.get().category_id == entry.category_id)
    checks['private_file_bytes'] = evidence.file.read() == b'%PDF-1.4\nSynthetic recovery evidence only\n%%EOF'
    evidence.file.close()
    client = Client()
    url = f'/staff/evidence/{evidence.pk}/'
    checks['anonymous_evidence_denied'] = client.get(url).status_code == 302
    outsider = get_user_model().objects.get(username='recovery-outsider')
    client.force_login(outsider)
    checks['unauthorised_evidence_denied'] = client.get(url).status_code == 404
    for username, key in [('recovery-judge', 'assigned_judge_evidence_allowed'), ('recovery-organiser', 'organiser_evidence_allowed')]:
        client.force_login(get_user_model().objects.get(username=username))
        response = client.get(url)
        raw = b''.join(response.streaming_content)
        checks[key] = (response.status_code == 200 and raw == b'%PDF-1.4\nSynthetic recovery evidence only\n%%EOF' and 'attachment' in response['Content-Disposition'] and 'no-store' in response['Cache-Control'])
        response.close()
    client.logout()
    checks['private_storage_not_publicly_mounted'] = client.get('/not-public/' + evidence.file.name).status_code == 404
    response = client.get('/')
    checks['restored_health_and_cms'] = (client.get('/health/').status_code == 200 and response.status_code == 200 and b'Recovered editable CMS marker' in response.content and SiteContent.objects.get().brand_name == 'Synthetic recovery bridge')
    # Independent SQL state read; sent is a fixture state, NOT actual SMTP delivery.
    before = {j.dedupe_key: (j.state, j.attempts, j.capture_path) for j in Outbox.objects.all()}
    captured = runtime / 'captures/outbox-2.eml'
    captured_before = hashlib.sha256(captured.read_bytes()).hexdigest()
    checks['restored_outbox_states'] = {v[0] for v in before.values()} == {'sent', 'captured', 'queued', 'processing'}
    # Explicit synthetic capture-only worker pass demonstrates existing replay guard.
    process_outbox()
    after = {j.dedupe_key: (j.state, j.attempts, j.capture_path) for j in Outbox.objects.all()}
    checks['outbox_sent_captured_not_replayed'] = (all(before['synthetic-' + state] == after['synthetic-' + state] for state in ['sent', 'captured', 'processing']) and captured_before == hashlib.sha256(captured.read_bytes()).hexdigest())
    checks['queued_job_replay_boundary_demonstrated_capture_only'] = after['synthetic-queued'][0] == 'captured'
    with closing(sqlite3.connect(runtime / 'db.sqlite3')) as db:
        checks['independent_sqlite_integrity'] = db.execute('PRAGMA integrity_check').fetchall() == [('ok',)] and db.execute('PRAGMA foreign_key_check').fetchall() == []
        checks['independent_sql_join'] = db.execute('SELECT COUNT(*) FROM awards_nomination n JOIN awards_nomineeresponse r ON r.nomination_id=n.id JOIN awards_evidence e ON e.nomination_id=n.id JOIN awards_category c ON n.category_id=c.id WHERE c.edition_id=n.edition_id').fetchone()[0] == 1
    from django.db import connections
    connections.close_all()
    if not all(checks.values()):
        raise RuntimeError('Recovery verification failed: ' + ', '.join(k for k, value in checks.items() if not value))
    print(json.dumps(checks, sort_keys=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work-root', type=Path)
    parser.add_argument('--proof', type=Path)
    parser.add_argument('--phase', choices=['seed', 'verify'])
    parser.add_argument('--runtime', type=Path)
    args = parser.parse_args()
    scratch = Path(os.environ['TMPDIR']).resolve()
    if args.phase:
        runtime = args.runtime.resolve()
        if not runtime.is_relative_to(scratch) or runtime == scratch:
            parser.error('Synthetic runtime must be inside task scratch')
        return seed(runtime) if args.phase == 'seed' else verify(runtime)
    root = args.work_root.resolve()
    if not root.is_relative_to(scratch):
        parser.error('work-root must be inside task scratch')
    private = Path(tempfile.mkdtemp(prefix='recovery-drill-', dir=root))
    os.chmod(private, 0o700)
    source = private / 'source'
    source.mkdir(mode=0o700)
    restored = private / 'restored'
    archive = private / 'snapshot.zip'
    commands = []
    def run(arguments):
        command = [sys.executable, *arguments]
        result = subprocess.run(command, cwd=APP, capture_output=True, text=True)
        commands.append({'argv': command, 'returncode': result.returncode})
        if result.returncode:
            raise RuntimeError('Isolated command failed:\n' + result.stderr)
        return result.stdout
    run([str(Path(__file__).resolve()), '--phase', 'seed', '--runtime', str(source)])
    run(['-m', 'awards.recovery', 'backup', '--source', str(source), '--archive', str(archive), '--offline-maintenance-confirmed'])
    run(['-m', 'awards.recovery', 'restore', '--archive', str(archive), '--destination', str(restored), '--offline-maintenance-confirmed'])
    with closing(sqlite3.connect(restored / 'db.sqlite3')) as db:
        preflight = db.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
        assert db.execute('SELECT COUNT(*) FROM auth_user').fetchone()[0] == 3
    # Verify every restored payload before Django clients create sessions/worker captures.
    import zipfile
    with zipfile.ZipFile(archive) as data:
        manifest = json.loads(data.read('manifest.json'))
    hashes = {name: hashlib.sha256((restored / name).read_bytes()).hexdigest() for name in manifest['files']}
    assert all(hashes[name] == metadata['sha256'] for name, metadata in manifest['files'].items())
    checks = json.loads(run([str(Path(__file__).resolve()), '--phase', 'verify', '--runtime', str(restored)]).strip().splitlines()[-1])
    checks.update(all_restored_payload_hashes_match_manifest=True, pre_app_integrity=preflight, secret_not_in_archive='.local-secret' not in manifest['files'])
    proof = {'passed': all(checks.values()), 'synthetic_only': True, 'mail_transport': 'capture only; no network SMTP', 'paths': {'private_artifacts': str(private), 'source': str(source), 'archive': str(archive), 'restored': str(restored)}, 'executed_commands': commands, 'checks': checks, 'restored_payload_sha256': hashes, 'limitations': ['Offline acknowledgement does not stop writers', 'Archives are not encrypted or authenticated by SHA-256', 'Filesystem ACL/encryption/offsite/retention/real hosting acceptance remain operational gates', 'Restored queued/failed jobs can replay; keep workers stopped pending review', 'Sent is a synthetic DB fixture, not an SMTP claim']}
    with args.proof.open('x', encoding='utf-8') as output:
        json.dump(proof, output, indent=2)
    print(json.dumps({'passed': proof['passed'], 'proof': str(args.proof), 'checks': len(checks)}))


if __name__ == '__main__':
    main()
