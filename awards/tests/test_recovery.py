"""Offline recovery contract; no access to the normal configured runtime."""
import importlib
from contextlib import closing
import sqlite3
import tempfile
from pathlib import Path
from django.test import SimpleTestCase

from .utils import TEST_TEMP_DIR
SCRATCH = TEST_TEMP_DIR


class OfflineRecoveryTests(SimpleTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='recovery-test-', dir=SCRATCH)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source = self.root / 'source'
        self.source.mkdir()
        with closing(sqlite3.connect(self.source / 'db.sqlite3')) as db:
            db.execute('CREATE TABLE synthetic (name TEXT)')
            db.execute('INSERT INTO synthetic VALUES (?)', ('Recovery fixture',))
            db.commit()
        (self.source / 'private').mkdir()
        (self.source / 'private/evidence.pdf').write_bytes(b'%PDF- synthetic recovery %%EOF')
        (self.source / 'captures').mkdir()
        (self.source / 'captures/outbox-1.eml').write_bytes(b'Synthetic captured not sent')
        (self.source / '.local-secret').write_text('synthetic-excluded-secret')
        self.archive = self.root / 'snapshot.zip'
        self.destination = self.root / 'restored'

    def test_backup_refuses_unsafe_paths_without_touching_data(self):
        api = self.api()
        for target in [self.source / 'inside.zip', self.root / '../escape.zip']:
            with self.subTest(target=target), self.assertRaises(api.RecoveryError):
                api.backup(self.source, target, offline_confirmed=True)
        self.assertFalse((self.source / 'inside.zip').exists())
        for target in [Path(__file__).resolve().parents[2] / 'var', self.root / '../unsafe']:
            with self.subTest(target=target), self.assertRaises(api.RecoveryError):
                api.restore(self.archive, target, offline_confirmed=True)

    def test_restore_rejects_corrupt_missing_tampered_and_traversal_members_atomically(self):
        import json
        import zipfile
        import hashlib
        api = self.api()
        api.backup(self.source, self.archive, offline_confirmed=True)
        with zipfile.ZipFile(self.archive) as z:
            original = {n: z.read(n) for n in z.namelist()}
        cases = ['corrupt', 'missing', 'tampered', 'traversal', 'extra', 'symlink']
        for case in cases:
            bad = self.root / f'{case}.zip'
            payload = dict(original)
            if case == 'missing':
                del payload['private/evidence.pdf']
            if case == 'tampered':
                payload['private/evidence.pdf'] = b'tampered'
            if case in {'traversal', 'extra', 'symlink'}:
                name = '../escape' if case == 'traversal' else 'private/extra'
                payload[name] = b'bad'
                if case != 'extra':
                    manifest = json.loads(payload['manifest.json'])
                    manifest['files'][name] = {'sha256': hashlib.sha256(b'bad').hexdigest(), 'size': 3}
                    payload['manifest.json'] = json.dumps(manifest).encode()
            if case == 'corrupt':
                bad.write_bytes(b'not a ZIP archive')
            else:
                with zipfile.ZipFile(bad, 'x') as z:
                    for name, value in payload.items():
                        if case == 'symlink' and name == 'private/extra':
                            info = zipfile.ZipInfo(name)
                            info.create_system = 3
                            info.external_attr = 0o120777 << 16
                            z.writestr(info, value)
                        else:
                            z.writestr(name, value)
            destination = self.root / f'restore-{case}'
            with self.subTest(case=case), self.assertRaises(api.RecoveryError):
                api.restore(bad, destination, offline_confirmed=True)
            self.assertFalse(destination.exists())
        self.assertFalse((self.root / 'escape').exists())
        self.assertEqual(list(self.root.glob('.recovery-*')), [])

    def test_backup_refuses_nonquiescent_missing_referenced_or_corrupt_database_without_archive(self):
        api = self.api()
        with self.assertRaises(api.RecoveryError):
            api.backup(self.source, self.archive)
        for sidecar in ['db.sqlite3-wal', 'db.sqlite3-journal', 'unknown.data']:
            path = self.source / sidecar
            path.write_bytes(b'pending')
            with self.subTest(sidecar=sidecar), self.assertRaises(api.RecoveryError):
                api.backup(self.source, self.archive, offline_confirmed=True)
            self.assertFalse(self.archive.exists())
            path.unlink()
        with closing(sqlite3.connect(self.source / 'db.sqlite3')) as db:
            db.execute('CREATE TABLE awards_evidence (file TEXT)')
            db.execute("INSERT INTO awards_evidence VALUES ('entries/999/missing.pdf')")
            db.commit()
        with self.assertRaises(api.RecoveryError):
            api.backup(self.source, self.archive, offline_confirmed=True)
        self.assertFalse(self.archive.exists())
        (self.source / 'db.sqlite3').write_bytes(b'corrupt SQLite')
        with self.assertRaises(api.RecoveryError):
            api.backup(self.source, self.archive, offline_confirmed=True)
        self.assertFalse(self.archive.exists())

    def test_existing_outputs_never_overwritten_and_cli_requires_offline_acknowledgement(self):
        import subprocess
        import sys
        api = self.api()
        self.archive.write_bytes(b'keep archive')
        with self.assertRaises(api.RecoveryError):
            api.backup(self.source, self.archive, offline_confirmed=True)
        self.assertEqual(self.archive.read_bytes(), b'keep archive')
        self.destination.mkdir()
        (self.destination / 'keep').write_bytes(b'unrelated data')
        with self.assertRaises(api.RecoveryError):
            api.restore(self.archive, self.destination, offline_confirmed=True)
        self.assertEqual((self.destination / 'keep').read_bytes(), b'unrelated data')
        result = subprocess.run([sys.executable, '-m', 'awards.recovery', 'backup', '--source', str(self.source), '--archive', str(self.root / 'cli.zip')], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / 'cli.zip').exists())
        result = subprocess.run([sys.executable, '-m', 'awards.recovery', 'backup', '--source', str(self.source), '--archive', str(self.root / 'cli.zip'), '--offline-maintenance-confirmed'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.root / 'cli.zip').exists())

    def test_symlink_source_is_rejected_where_supported(self):
        api = self.api()
        link = self.source / 'private/link'
        try:
            link.symlink_to(self.source / 'captures', target_is_directory=True)
        except OSError:
            # Windows permits directory junctions without symlink privilege.
            import subprocess
            import os
            if os.name != 'nt':
                self.skipTest('Host does not permit symlink creation')
            result = subprocess.run(['cmd.exe', '/c', 'mklink', '/J', str(link), str(self.source / 'captures')], capture_output=True, text=True)
            if result.returncode:
                self.skipTest('Host permits neither symlinks nor junctions')
            self.addCleanup(lambda: link.rmdir() if link.exists() else None)
        with self.assertRaises(api.RecoveryError):
            api.backup(self.source, self.archive, offline_confirmed=True)
        self.assertFalse(self.archive.exists())

    def test_real_filebacked_django_restore_drill(self):
        import json
        import subprocess
        import sys
        from .utils import recovery_drill_script
        script = recovery_drill_script(Path(__file__).resolve().parents[2])
        proof = self.root / 'proof.json'
        import os
        result = subprocess.run([sys.executable, str(script), '--work-root', str(self.root), '--proof', str(proof)], capture_output=True, text=True, env={**os.environ, 'TMPDIR': str(SCRATCH)})
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(proof.read_text())
        self.assertTrue(report['passed'])
        self.assertTrue(report['checks']['restored_relationships'])
        self.assertTrue(report['checks']['outbox_sent_captured_not_replayed'])
        self.assertTrue(report['checks']['unauthorised_evidence_denied'])
        self.assertTrue(report['checks']['restored_health_and_cms'])

    def test_backup_rejects_hardlinked_database(self):
        import os
        api = self.api()
        alias = self.root / 'database-alias'
        os.link(self.source / 'db.sqlite3', alias)
        with self.assertRaises(api.RecoveryError):
            api.backup(self.source, self.archive, offline_confirmed=True)
        self.assertFalse(self.archive.exists())
        self.assertTrue(alias.exists())

    def test_unreadable_storage_fails_closed_instead_of_silently_omitting_files(self):
        import os
        from unittest.mock import patch
        api = self.api()
        original = os.scandir
        def denied(path):
            if not isinstance(path, int) and Path(path) == self.source / 'private':
                raise PermissionError('Synthetic storage fault')
            return original(path)
        with patch('awards.recovery.os.scandir', side_effect=denied):
            with self.assertRaises(api.RecoveryError):
                api.backup(self.source, self.archive, offline_confirmed=True)
        self.assertFalse(self.archive.exists())

    def test_malformed_or_duplicate_manifest_refused(self):
        import zipfile
        api = self.api()
        api.backup(self.source, self.archive, offline_confirmed=True)
        with zipfile.ZipFile(self.archive) as z:
            original = {n: z.read(n) for n in z.namelist()}
        for number, metadata in enumerate([b'[]', b'{"format":1,"format":1,"files":{}}']):
            bad = self.root / f'metadata-{number}.zip'
            with zipfile.ZipFile(bad, 'x') as z:
                for name, value in original.items():
                    z.writestr(name, metadata if name == 'manifest.json' else value)
            with self.assertRaises(api.RecoveryError):
                api.restore(bad, self.destination, offline_confirmed=True)
            self.assertFalse(self.destination.exists())

    def test_restore_fails_closed_on_platform_without_exclusive_directory_publication(self):
        from unittest.mock import patch
        api = self.api()
        api.backup(self.source, self.archive, offline_confirmed=True)
        with patch('awards.recovery.EXCLUSIVE_DIRECTORY_RENAME_SUPPORTED', False, create=True):
            with self.assertRaises(api.RecoveryError):
                api.restore(self.archive, self.destination, offline_confirmed=True)
        self.assertFalse(self.destination.exists())

    def test_restore_publication_cannot_overwrite_racing_destination(self):
        from unittest.mock import patch
        api = self.api()
        api.backup(self.source, self.archive, offline_confirmed=True)
        rename = Path.rename
        def race(stage, destination):
            destination.mkdir()
            (destination / 'keep').write_bytes(b'unrelated concurrent output')
            return rename(stage, destination)
        with patch.object(Path, 'rename', race):
            with self.assertRaises(api.RecoveryError):
                api.restore(self.archive, self.destination, offline_confirmed=True)
        self.assertEqual((self.destination / 'keep').read_bytes(), b'unrelated concurrent output')

    def test_recovered_settings_require_explicit_external_runtime_and_force_capture(self):
        import os
        import secrets
        import subprocess
        import sys
        api = self.api()
        api.backup(self.source, self.archive, offline_confirmed=True)
        api.restore(self.archive, self.destination, offline_confirmed=True)
        env = {**os.environ, 'DJANGO_SETTINGS_MODULE': 'bridge.recovery_settings', 'RECOVERY_VAR_DIR': str(self.destination), 'DJANGO_SECRET_KEY': secrets.token_urlsafe(64), 'DJANGO_DEBUG': '1', 'EMAIL_TRANSPORT': 'smtp'}
        code = "import django; django.setup(); from django.conf import settings; import sqlite3; from contextlib import closing; assert settings.EMAIL_TRANSPORT == 'capture'; assert str(settings.DATABASES['default']['NAME']) == str(settings.VAR_DIR / 'db.sqlite3'); assert settings.MEDIA_ROOT == settings.VAR_DIR / 'private'; print('isolated settings verified')"
        result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        env['RECOVERY_VAR_DIR'] = str(Path(__file__).resolve().parents[2] / 'var')
        result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, env=env)
        self.assertNotEqual(result.returncode, 0)
        env.pop('RECOVERY_VAR_DIR')
        result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, env=env)
        self.assertNotEqual(result.returncode, 0)

    def test_offline_read_checks_do_not_create_wal_sidecars_in_source(self):
        api = self.api()
        with closing(sqlite3.connect(self.source / 'db.sqlite3')) as db:
            self.assertEqual(db.execute('PRAGMA journal_mode=WAL').fetchone(), ('wal',))
        self.assertFalse((self.source / 'db.sqlite3-wal').exists())
        api.backup(self.source, self.archive, offline_confirmed=True)
        self.assertFalse((self.source / 'db.sqlite3-wal').exists())
        self.assertFalse((self.source / 'db.sqlite3-shm').exists())

    def api(self):
        try:
            return importlib.import_module('awards.recovery')
        except ImportError:
            self.fail('Maintained offline recovery utility is not implemented')

    def test_offline_round_trip_preserves_database_and_private_bytes_excludes_secret(self):
        api = self.api()
        api.backup(self.source, self.archive, offline_confirmed=True)
        api.restore(self.archive, self.destination, offline_confirmed=True)
        with closing(sqlite3.connect(self.destination / 'db.sqlite3')) as db:
            self.assertEqual(db.execute('SELECT name FROM synthetic').fetchall(), [('Recovery fixture',)])
        self.assertEqual((self.destination / 'private/evidence.pdf').read_bytes(), (self.source / 'private/evidence.pdf').read_bytes())
        self.assertEqual((self.destination / 'captures/outbox-1.eml').read_bytes(), b'Synthetic captured not sent')
        self.assertFalse((self.destination / '.local-secret').exists())
