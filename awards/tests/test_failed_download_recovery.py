"""SEC-01: real private download failures, with no public crash route or live data."""
from datetime import timedelta
from io import BytesIO
import hashlib
import secrets
import tempfile
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.http import FileResponse, HttpResponse, JsonResponse, StreamingHttpResponse
from django.test import Client, RequestFactory, SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from awards.errors import PreviewErrorPresentationMiddleware
from awards.models import Category, Edition, Evidence, JudgeAssignment, Nomination, NomineeResponse
from .utils import TEST_TEMP_DIR


@override_settings(ALLOWED_HOSTS=['testserver'], SECURE_SSL_REDIRECT=False)
class FailedDownloadRecoveryTests(TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='security01-', dir=TEST_TEMP_DIR)
        self.addCleanup(temporary.cleanup)
        storage = override_settings(MEDIA_ROOT=temporary.name)
        storage.enable()
        self.addCleanup(storage.disable)
        deadline = timezone.now() + timedelta(days=1)
        edition = Edition.objects.create(slug='security01', label='Synthetic', response_deadline=deadline)
        category = Category.objects.create(edition=edition, slug='security01', name='Synthetic')
        self.token = secrets.token_urlsafe(32)
        entry = Nomination.objects.create(
            edition=edition, category=category, nominee_name='Synthetic nominee',
            nominee_email='nominee@example.invalid', nominator_name='Synthetic nominator',
            nominator_email='nominator@example.invalid', fingerprint='security01',
            status='complete', token_digest=hashlib.sha256(self.token.encode()).hexdigest(),
            token_expires_at=deadline,
        )
        NomineeResponse.objects.create(nomination=entry, completed_at=timezone.now())
        self.item = Evidence.objects.create(
            nomination=entry, file=ContentFile(b'%PDF-security01-synthetic', name='proof.pdf'),
            original_name='proof.pdf', content_type='application/pdf',
        )
        self.judge = get_user_model().objects.create_user('security01-reviewer')
        JudgeAssignment.objects.create(judge=self.judge, category=category)
        self.client = Client(raise_request_exception=False)
        self.client.force_login(self.judge)
        self.routes = {
            'nominee': f'/nominee/{self.token}/evidence/{self.item.pk}/',
            'reviewer': f'/staff/evidence/{self.item.pk}/',
        }

    def assert_safe_error(self, response, status):
        # Boolean assertions intentionally never persist response bodies/capabilities
        # in a failing test transcript. Server-side diagnostics are captured separately.
        self.assertEqual(response.status_code, status)
        body = response.content.decode()
        self.assertTrue('client-rollout.css' in body, 'Expected branded recovery HTML')
        heading = 'We can’t open that page.' if status == 404 else 'Something went wrong.'
        self.assertTrue(heading in body, 'Expected constant recovery heading')
        for private_value in (self.token, 'SYNTHETIC_REVIEW_SENTINEL',
                              'SYNTHETIC_PRIVATE_EXCEPTION_SENTINEL',
                              'Traceback', 'URLconf', 'Technical 404'):
            self.assertFalse(private_value in body, 'Recovery HTML disclosed private/debug data')
        self.assertIn('no-store', response['Cache-Control'])
        self.assertEqual(response['X-Robots-Tag'], 'noindex, nofollow')
        self.assertEqual(response['Referrer-Policy'], 'same-origin')
        self.assertFalse(response.streaming)
        self.assertFalse(response.has_header('Content-Disposition'))

    def test_invalid_nominee_capability_is_safe_in_both_debug_modes(self):
        for debug in (True, False):
            with self.subTest(debug=debug), override_settings(DEBUG=debug):
                with self.assertLogs('django.request', level='WARNING'):
                    response = self.client.get('/nominee/SYNTHETIC_REVIEW_SENTINEL/evidence/1/')
                self.assert_safe_error(response, 404)

    def test_missing_evidence_record_is_safe_for_both_routes_and_debug_modes(self):
        self.item.delete()
        for debug in (True, False):
            for role, route in self.routes.items():
                with self.subTest(debug=debug, role=role), override_settings(DEBUG=debug):
                    with self.assertLogs('django.request', level='WARNING'):
                        response = self.client.get(route)
                    self.assert_safe_error(response, 404)

    def test_missing_private_file_is_safe_for_both_routes_and_debug_modes(self):
        self.item.file.storage.delete(self.item.file.name)
        for debug in (True, False):
            for role, route in self.routes.items():
                with self.subTest(debug=debug, role=role), override_settings(DEBUG=debug):
                    with self.assertLogs('django.request', level='WARNING'):
                        response = self.client.get(route)
                    self.assert_safe_error(response, 404)

    def test_download_exception_is_safe_but_server_diagnostics_remain(self):
        from django.db.models.fields.files import FieldFile
        from django.core.signals import got_request_exception
        for debug in (True, False):
            for role, route in self.routes.items():
                with self.subTest(debug=debug, role=role), override_settings(DEBUG=debug):
                    signals = []
                    def observed(sender, **kwargs):
                        signals.append(True)
                    got_request_exception.connect(observed, weak=False)
                    try:
                        with patch.object(FieldFile, 'open', side_effect=RuntimeError('SYNTHETIC_PRIVATE_EXCEPTION_SENTINEL')):
                            with self.assertLogs('django.request', level='ERROR') as logs:
                                response = self.client.get(route)
                        self.assertTrue(signals, 'Django exception signal was lost')
                        self.assertTrue(any('SYNTHETIC_PRIVATE_EXCEPTION_SENTINEL' in line for line in logs.output),
                                        'Server exception diagnostics were lost')
                        self.assert_safe_error(response, 500)
                    finally:
                        got_request_exception.disconnect(observed)

    def test_unassigned_reviewer_gets_safe_404_in_both_debug_modes(self):
        JudgeAssignment.objects.all().delete()
        for debug in (True, False):
            with self.subTest(debug=debug), override_settings(DEBUG=debug):
                with self.assertLogs('django.request', level='WARNING'):
                    response = self.client.get(self.routes['reviewer'])
                self.assert_safe_error(response, 404)

    def test_authorised_download_bytes_and_security_headers_are_unchanged(self):
        for debug in (True, False):
            for role, route in self.routes.items():
                with self.subTest(debug=debug, role=role), override_settings(DEBUG=debug):
                    response = self.client.get(route)
                    # Client wraps streaming_content, resetting file_to_stream;
                    # retain the actual file owner before close clears closers.
                    stream = response._resource_closers[0].__self__ if response.streaming else None
                    try:
                        self.assertEqual(response.status_code, 200)
                        self.assertTrue(response.streaming)
                        self.assertEqual(response['Content-Type'], 'application/pdf')
                        self.assertEqual(response['Content-Disposition'], 'attachment; filename="proof.pdf"')
                        self.assertEqual(response['Content-Length'], str(len(b'%PDF-security01-synthetic')))
                        self.assertEqual(response['Referrer-Policy'], 'no-referrer')
                        self.assertEqual(response['Content-Security-Policy'], "sandbox; default-src 'none'")
                        self.assertEqual(response['X-Robots-Tag'], 'noindex, nofollow')
                        self.assertIn('no-store', response['Cache-Control'])
                        self.assertEqual(b''.join(response.streaming_content), b'%PDF-security01-synthetic')
                    finally:
                        # Client's iterator closes once with Django's test signal
                        # protection. Drain on assertion failure too; never emit
                        # request_finished a second time inside TestCase.atomic.
                        if response.streaming and not response.closed:
                            for _ in response.streaming_content:
                                pass
                        self.assertTrue(response.closed)
                        if stream is not None:
                            self.assertTrue(stream.closed)

    def test_authorised_export_failures_are_safe_in_both_debug_modes(self):
        from django.http import Http404
        organiser = get_user_model().objects.create_user('security01-organiser', is_staff=True, is_superuser=True)
        self.client.force_login(organiser)
        for debug in (True, False):
            for status, exception in ((404, Http404('SYNTHETIC_PRIVATE_EXCEPTION_SENTINEL')),
                                      (500, RuntimeError('SYNTHETIC_PRIVATE_EXCEPTION_SENTINEL'))):
                with self.subTest(debug=debug, status=status), override_settings(DEBUG=debug):
                    # Reach the real export after authorisation/querying; fail while
                    # serialising a synthetic row, not a test-only crash endpoint.
                    with patch('awards.views.csv_safe', side_effect=exception):
                        with self.assertLogs('django.request', level='WARNING') as logs:
                            response = self.client.get('/staff/export/')
                    if status == 500:
                        self.assertTrue(any('SYNTHETIC_PRIVATE_EXCEPTION_SENTINEL' in line for line in logs.output),
                                        'Export exception diagnostics were lost')
                    self.assert_safe_error(response, status)

    def test_authorised_export_csv_and_validation_status_are_preserved(self):
        organiser = get_user_model().objects.create_user('security01-export-control', is_staff=True, is_superuser=True)
        self.client.force_login(organiser)
        for debug in (True, False):
            with self.subTest(debug=debug), override_settings(DEBUG=debug):
                response = self.client.get('/staff/export/')
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response['Content-Type'], 'text/csv; charset=utf-8')
                self.assertEqual(response['Content-Disposition'], 'attachment; filename="nominations.csv"')
                self.assertTrue(b'Synthetic nominee' in response.content, 'CSV fixture row was lost')
                self.assertFalse(b'client-rollout.css' in response.content, 'CSV was rewritten')
                self.assertEqual(response['Referrer-Policy'], 'no-referrer')
                self.assertIn('no-store', response['Cache-Control'])
                with self.assertLogs('django.request', level='WARNING'):
                    invalid = self.client.get('/staff/export/?edition=not-numeric')
                self.assertEqual(invalid.status_code, 400)
                self.assertFalse(b'Traceback' in invalid.content, 'Validation exposed diagnostics')
                self.assertIn('no-store', invalid['Cache-Control'])

@override_settings(ALLOWED_HOSTS=['testserver'], SECURE_SSL_REDIRECT=False)
class DownloadMiddlewareGuardTests(SimpleTestCase):
    # RequestFactory responses are not owned by the test client. Exercise these
    # database-free guards outside TestCase atomics and close them normally.
    def test_response_based_download_exemptions_preserve_status_headers_and_bytes(self):
        for debug in (True, False):
            for status in (200, 400, 404, 500):
                for kind in ('json', 'csv', 'attachment', 'streaming', 'file'):
                    with self.subTest(debug=debug, status=status, kind=kind), override_settings(DEBUG=debug):
                        if kind == 'json':
                            response = JsonResponse({'error': 'synthetic'}, status=status)
                        elif kind == 'csv':
                            response = HttpResponse('synthetic,csv', status=status, content_type='text/csv')
                        elif kind == 'attachment':
                            response = HttpResponse('synthetic attachment HTML', status=status)
                            response['Content-Disposition'] = 'attachment; filename="proof.html"'
                        elif kind == 'streaming':
                            response = StreamingHttpResponse(iter([b'synthetic stream HTML']), status=status)
                        else:
                            response = FileResponse(BytesIO(b'synthetic file'), status=status)
                        stream = response.file_to_stream if kind == 'file' else None
                        response['X-Security01-Control'] = 'unchanged'
                        headers = dict(response.headers)
                        expected = b''.join(response.streaming_content) if response.streaming else response.content
                        if response.streaming:
                            response.streaming_content = iter([expected])
                        try:
                            result = PreviewErrorPresentationMiddleware(lambda request: response)(
                                RequestFactory().get('/nominee/SYNTHETIC_REVIEW_SENTINEL/evidence/1/'))
                            self.assertIs(result, response)
                            self.assertEqual(result.status_code, status)
                            self.assertEqual(dict(result.headers), headers)
                            actual = b''.join(result.streaming_content) if result.streaming else result.content
                            self.assertEqual(actual, expected)
                        finally:
                            response.close()
                            self.assertTrue(response.closed)
                            if stream is not None:
                                self.assertTrue(stream.closed)

    def test_html_error_rewrite_preserves_unrelated_headers_and_corrects_length(self):
        for status in (400, 404, 500):
            with self.subTest(status=status), override_settings(DEBUG=True):
                response = HttpResponse('SYNTHETIC_PRIVATE_EXCEPTION_SENTINEL', status=status)
                response['Content-Length'] = str(len(response.content))
                response['X-Security01-Control'] = 'unchanged'
                response['Retry-After'] = '37'
                response['Content-Security-Policy'] = "default-src 'none'"
                response.set_cookie('security01', 'synthetic-cookie')
                original_cookies = response.cookies.output()
                result = PreviewErrorPresentationMiddleware(lambda request: response)(
                    RequestFactory().get('/staff/evidence/1/'))
                self.assertIs(result, response)
                self.assertEqual(result.status_code, status)
                self.assertEqual(result['Content-Length'], str(len(result.content)))
                self.assertEqual(result['X-Security01-Control'], 'unchanged')
                self.assertEqual(result['Retry-After'], '37')
                self.assertEqual(result['Content-Security-Policy'], "default-src 'none'")
                self.assertTrue(result.cookies.output() == original_cookies, 'Response cookies changed')
                self.assertTrue(b'client-rollout.css' in result.content, 'Expected branded HTML')
                self.assertFalse(b'SYNTHETIC_PRIVATE_EXCEPTION_SENTINEL' in result.content,
                                 'Exception sentinel was disclosed')
