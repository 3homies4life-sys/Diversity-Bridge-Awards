from copy import deepcopy
from django.conf import settings
TEMPLATE_SETTINGS = deepcopy(settings.TEMPLATES)
TEMPLATE_SETTINGS[0]["APP_DIRS"] = False
TEMPLATE_SETTINGS[0]["OPTIONS"]["loaders"] = [("django.template.loaders.locmem.Loader", {"base.html":"<!doctype html><html lang='en'><head><title>{% block title %}{% endblock %}</title>{% block extra_head %}{% endblock %}</head><body>{% for message in messages %}<p>{{ message }}</p>{% endfor %}{% block content %}{% endblock %}</body></html>"}),"django.template.loaders.filesystem.Loader","django.template.loaders.app_directories.Loader"]


import os, tempfile
from pathlib import Path
TEST_TEMP_DIR=Path(os.environ.get("TMPDIR") or Path(tempfile.gettempdir())/"diversity-bridge-tests")
TEST_TEMP_DIR.mkdir(parents=True,exist_ok=True)

def recovery_drill_script(website):
    """Resolve the supplied helper in the handover or original source layout."""
    website=Path(website).resolve()
    parent=website.parent
    candidates=(website/"awards/tests/recovery_drill.py",
                parent/"04 - Technical handover/qa/recovery_drill.py",
                parent/"04 - Tests and Evidence/recovery_drill.py")
    for script in candidates:
        if script.is_file():
            return script
    raise RuntimeError("The supplied recovery drill is missing. Keep the complete Website source, including awards/tests/recovery_drill.py. Legacy handover/V5 helper layouts are also supported.")
