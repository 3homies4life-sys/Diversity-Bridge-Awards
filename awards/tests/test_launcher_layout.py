"""Launcher menu recovery-helper discovery in supported source layouts."""
import tempfile
from pathlib import Path
from django.test import SimpleTestCase
from .utils import TEST_TEMP_DIR
from . import utils


class LauncherLayoutTests(SimpleTestCase):
    def test_handover_direct_test_option_resolves_supplied_recovery_helper(self):
        self.assertTrue(hasattr(utils, 'recovery_drill_script'), 'Direct test menu needs handover helper resolution')
        with tempfile.TemporaryDirectory(dir=TEST_TEMP_DIR) as temp:
            website = Path(temp) / '02 - Website'; website.mkdir()
            helper = Path(temp) / '04 - Technical handover/qa/recovery_drill.py'
            helper.parent.mkdir(parents=True); helper.write_text('# synthetic helper', encoding='utf-8')
            self.assertEqual(utils.recovery_drill_script(website), helper)

    def test_legacy_layout_still_resolves_and_missing_helper_fails_not_skips(self):
        self.assertTrue(hasattr(utils, 'recovery_drill_script'), 'Direct test menu needs helper discovery')
        with tempfile.TemporaryDirectory(dir=TEST_TEMP_DIR) as temp:
            website = Path(temp) / '03 - Website'; website.mkdir()
            with self.assertRaisesRegex(RuntimeError, 'recovery drill'):
                utils.recovery_drill_script(website)
            helper = Path(temp) / '04 - Tests and Evidence/recovery_drill.py'
            helper.parent.mkdir(); helper.write_text('# synthetic helper', encoding='utf-8')
            self.assertEqual(utils.recovery_drill_script(website), helper)

    def test_bundled_recovery_helper_keeps_website_source_self_contained(self):
        self.assertTrue(hasattr(utils, 'recovery_drill_script'))
        with tempfile.TemporaryDirectory(dir=TEST_TEMP_DIR) as temp:
            website = Path(temp) / '02 - Website'; website.mkdir()
            helper = website / 'awards/tests/recovery_drill.py'
            helper.parent.mkdir(parents=True); helper.write_text('# synthetic helper', encoding='utf-8')
            self.assertEqual(utils.recovery_drill_script(website), helper)

    def test_recovery_respects_configured_scratch_without_hermes_profile(self):
        import os, subprocess, sys
        with tempfile.TemporaryDirectory(dir=TEST_TEMP_DIR) as temp:
            code = "import django; django.setup(); import os; from pathlib import Path; from awards.tests import test_recovery; assert test_recovery.SCRATCH == Path(os.environ['TMPDIR'])"
            result = subprocess.run([sys.executable, '-B', '-c', code], cwd=Path(__file__).resolve().parents[2], env={**os.environ, 'TMPDIR':temp}, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_visible_menu_labels_real_synthetic_checks(self):
        menu = (Path(__file__).resolve().parents[2] / 'Start Local App.cmd').read_text()
        self.assertIn('Run backend tests (synthetic data, includes recovery drill)', menu)
        self.assertIn('manage.py test awards.tests -v 2', menu)
