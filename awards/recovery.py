"""Offline SQLite/local-storage recovery. Does not import Django settings.

All writers MUST be stopped for the entire operation. The acknowledgement is
an operator assertion, not a lock, service stop or online-consistency mechanism.
"""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import zipfile


class RecoveryError(ValueError):
    """Fail-closed recovery validation error."""


def _digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _database_check(root):
    # Immutable is appropriate ONLY because all writers are stopped and source
    # sidecars were refused; it avoids read-only WAL connections creating SHM/WAL.
    with closing(sqlite3.connect((root / 'db.sqlite3').as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
        if db.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
            raise RecoveryError('SQLite integrity check failed')
        if db.execute('PRAGMA foreign_key_check').fetchall():
            raise RecoveryError('SQLite foreign key check failed')
        references = (
            ('awards_evidence', 'file', 'private'),
            ('awards_sponsor', 'logo', 'private'),
            ('awards_supporter', 'logo', 'private'),
            ('awards_sitecontent', 'story_stone_image', 'private'),
            ('awards_sitecontent', 'keystone_image', 'private'),
            ('awards_outbox', 'capture_path', 'captures'),
        )
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table, column, prefix in references:
            if table not in tables:
                continue
            # Identifiers are fixed constants above, never archive/operator input.
            for (name,) in db.execute(f'SELECT "{column}" FROM "{table}" WHERE "{column}" != \'\''):
                relative = _member(prefix + '/' + name)
                path = _safe_path(root / relative)
                if not path.is_file():
                    raise RecoveryError('Database references a missing stored file')



PROJECT_ROOT = Path(__file__).resolve().parents[1]
# Windows rename refuses an existing directory. POSIX rename may replace an
# empty destination, so do not silently claim the same guarantee there.
EXCLUSIVE_DIRECTORY_RENAME_SUPPORTED = os.name == 'nt'


def _safe_path(value):
    path = Path(value)
    if not path.is_absolute() or '..' in path.parts:
        raise RecoveryError('Use an absolute path without parent traversal')
    for ancestor in (path, *path.parents):
        if ancestor.is_symlink() or (hasattr(ancestor, 'is_junction') and ancestor.is_junction()):
            raise RecoveryError('Symlinks and junctions are not permitted')
    return path


def _destination(value):
    path = _safe_path(value)
    if path == PROJECT_ROOT or path.is_relative_to(PROJECT_ROOT):
        raise RecoveryError('Recovery outputs must be outside the release/configured runtime')
    if path.exists():
        raise RecoveryError('Output must not already exist')
    if not path.parent.is_dir():
        raise RecoveryError('Output parent must exist and be access-controlled')
    return path


def backup(source, archive, *, offline_confirmed=False):
    try:
        return _backup(source, archive, offline_confirmed=offline_confirmed)
    except (OSError, sqlite3.DatabaseError, zipfile.BadZipFile) as exc:
        raise RecoveryError('Backup failed validation or I/O; archive not published') from exc


def _backup(source, archive, *, offline_confirmed=False):
    source, archive = _safe_path(source), _destination(archive)
    if archive.is_relative_to(source):
        raise RecoveryError('Archive must be outside source runtime')
    if not offline_confirmed:
        raise RecoveryError('Stop all web/worker/scheduled writers and acknowledge offline maintenance')
    allowed = {'db.sqlite3', 'private', 'captures', '.local-secret', 'staticfiles'}
    if any(p.name not in allowed for p in source.iterdir()):
        raise RecoveryError('Unknown runtime files or SQLite sidecars; investigate/checkpoint offline first')
    _safe_path(source / 'db.sqlite3')
    if (source / 'db.sqlite3').stat().st_nlink != 1:
        raise RecoveryError('Hardlinked databases are not permitted')
    paths = [source / 'db.sqlite3']
    for name in ('private', 'captures'):
        base = source / name
        _safe_path(base)
        def scan_error(error):
            raise error
        if not base.exists():
            continue
        if not base.is_dir():
            raise RecoveryError('Storage root must be a directory')
        for directory, dirs, files in os.walk(base, followlinks=False, onerror=scan_error):
            for filename in dirs + files:
                path = _safe_path(Path(directory) / filename)
                if not path.is_dir():
                    import stat
                    if not stat.S_ISREG(path.stat().st_mode) or path.stat().st_nlink != 1:
                        raise RecoveryError('Only regular non-hardlinked source files are permitted')
                    _member(path.relative_to(source).as_posix())
                    paths.append(path)
    _database_check(source)
    manifest = {'format': 1, 'files': {p.relative_to(source).as_posix(): {'sha256': _digest(p), 'size': p.stat().st_size} for p in paths}}
    with tempfile.TemporaryDirectory(prefix='.recovery-', dir=archive.parent) as temporary:
        stage = Path(temporary) / 'snapshot.zip'
        with zipfile.ZipFile(stage, 'x', compression=zipfile.ZIP_DEFLATED) as output:
            for path in paths:
                output.write(path, path.relative_to(source).as_posix())
            output.writestr('manifest.json', json.dumps(manifest, sort_keys=True))
        os.chmod(stage, 0o600)
        with stage.open('r+b') as stream:
            os.fsync(stream.fileno())
        # Exclusive hard-link publication never overwrites an existing archive.
        os.link(stage, archive)
    return manifest


def _member(name):
    from pathlib import PurePosixPath
    import re
    path = PurePosixPath(name)
    if (not name or path.is_absolute() or path.as_posix() != name
            or any(part in {'.', '..'} for part in path.parts)
            or '\\' in name or ':' in name or '\x00' in name
            or not (name == 'db.sqlite3' or name.startswith(('private/', 'captures/')))):
        raise RecoveryError('Unsafe archive member')
    for part in path.parts:
        if part.endswith(('.', ' ')) or re.match(r'(?i)^(con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\.|$)', part):
            raise RecoveryError('Unsafe portable filename')
    return name


def _manifest(data):
    import re
    import stat
    members = data.infolist()
    names = [item.filename for item in members]
    if len(names) != len(set(n.casefold() for n in names)) or 'manifest.json' not in names:
        raise RecoveryError('Duplicate/missing archive metadata')
    if data.getinfo('manifest.json').file_size > 8 * 1024 * 1024:
        raise RecoveryError('Manifest too large')
    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise RecoveryError('Duplicate manifest field')
            result[key] = value
        return result
    manifest = json.loads(data.read('manifest.json'), object_pairs_hook=unique_object)
    if not isinstance(manifest, dict) or manifest.get('format') != 1 or not isinstance(manifest.get('files'), dict):
        raise RecoveryError('Unsupported manifest')
    files = manifest['files']
    if 'db.sqlite3' not in files or set(names) != set(files) | {'manifest.json'}:
        raise RecoveryError('Missing or unexpected archive file')
    for name, info in files.items():
        _member(name)
        item = data.getinfo(name)
        mode = item.external_attr >> 16
        if item.is_dir() or (stat.S_IFMT(mode) not in {0, stat.S_IFREG}):
            raise RecoveryError('Only regular files are permitted')
        if (not isinstance(info, dict) or type(info.get('size')) is not int
                or not 0 <= info['size'] <= 16 * 1024**3
                or not re.fullmatch('[0-9a-f]{64}', str(info.get('sha256', '')))
                or item.file_size != info['size']):
            raise RecoveryError('Invalid file metadata')
    if sum(info['size'] for info in files.values()) > 64 * 1024**3:
        raise RecoveryError('Archive exceeds local recovery size limit')
    return manifest


def restore(archive, destination, *, offline_confirmed=False):
    try:
        return _restore(archive, destination, offline_confirmed=offline_confirmed)
    except (OSError, zipfile.BadZipFile, KeyError, TypeError, json.JSONDecodeError, sqlite3.DatabaseError, RuntimeError) as exc:
        raise RecoveryError('Restore failed validation or I/O; destination not published') from exc


def _restore(archive, destination, *, offline_confirmed=False):
    if not EXCLUSIVE_DIRECTORY_RENAME_SUPPORTED:
        raise RecoveryError('Restore publication currently supports Windows only; port/test an exclusive directory rename before use on another OS')
    archive, destination = _safe_path(archive), _destination(destination)
    if not offline_confirmed:
        raise RecoveryError('Stop all writers and acknowledge offline maintenance')
    if destination.exists():
        raise RecoveryError('Restore requires a new nonexistent directory')
    with tempfile.TemporaryDirectory(prefix='.recovery-', dir=destination.parent) as temporary:
        stage = Path(temporary) / 'runtime'
        stage.mkdir(mode=0o700)
        with zipfile.ZipFile(archive) as data:
            manifest = _manifest(data)
            for name, info in manifest['files'].items():
                path = stage / name
                path.parent.mkdir(parents=True, exist_ok=True)
                with data.open(name) as input_file, path.open('xb') as output:
                    shutil.copyfileobj(input_file, output)
                os.chmod(path, 0o600)
                if path.stat().st_size != info['size'] or _digest(path) != info['sha256']:
                    raise RecoveryError('Archive file hash/size mismatch')
        _database_check(stage)
        stage.rename(destination)
    return manifest


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='operation', required=True)
    for operation in ('backup', 'restore'):
        command = sub.add_parser(operation)
        command.add_argument('--archive', required=True)
        command.add_argument('--source' if operation == 'backup' else '--destination', required=True)
        command.add_argument('--offline-maintenance-confirmed', action='store_true', help='Operator confirms every web/worker/scheduled writer is stopped; does not enforce it')
    args = parser.parse_args(argv)
    try:
        if args.operation == 'backup':
            manifest = backup(args.source, args.archive, offline_confirmed=args.offline_maintenance_confirmed)
        else:
            manifest = restore(args.archive, args.destination, offline_confirmed=args.offline_maintenance_confirmed)
    except RecoveryError as exc:
        parser.exit(2, f'Recovery refused: {exc}\n')
    print(json.dumps({'operation': args.operation, 'verified_files': len(manifest['files']), 'offline_operator_assertion_only': True}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
