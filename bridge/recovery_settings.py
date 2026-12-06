"""Opt-in recovered runtime, outside releases, with capture-only mail.

Never selected by the local preview launcher. Supply RECOVERY_VAR_DIR and
DJANGO_SECRET_KEY through the operator environment, not checked-in secrets.
All base deployment host/HTTPS/security checks remain in force.
"""
import os
from pathlib import Path
from django.core.exceptions import ImproperlyConfigured
from awards.recovery import PROJECT_ROOT, _safe_path, RecoveryError

if not os.environ.get('DJANGO_SECRET_KEY'):
    raise ImproperlyConfigured('Recovery requires an explicit host-managed DJANGO_SECRET_KEY')
if not os.environ.get('RECOVERY_VAR_DIR'):
    raise ImproperlyConfigured('RECOVERY_VAR_DIR must identify the new restored runtime')
try:
    recovered = _safe_path(Path(os.environ['RECOVERY_VAR_DIR']))
    if recovered == PROJECT_ROOT or recovered.is_relative_to(PROJECT_ROOT) or not (recovered / 'db.sqlite3').is_file():
        raise RecoveryError('Recovered runtime must exist outside the release/configured runtime')
    _safe_path(recovered / 'db.sqlite3')
    _safe_path(recovered / 'private')
    _safe_path(recovered / 'captures')
except RecoveryError as exc:
    raise ImproperlyConfigured(str(exc)) from exc

from .settings import *  # noqa: F403 - inherit, never weaken base deployment checks
VAR_DIR = recovered
DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': VAR_DIR / 'db.sqlite3', 'OPTIONS': {'timeout': 30}}}
MEDIA_ROOT = VAR_DIR / 'private'
STATIC_ROOT = VAR_DIR / 'staticfiles'
EMAIL_TRANSPORT = 'capture'  # Cannot be switched to SMTP by an inherited env var.
