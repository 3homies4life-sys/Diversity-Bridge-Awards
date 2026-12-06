"""Real route recovery contracts; isolated test DB only, no external services."""
from django.test import SimpleTestCase, TestCase, override_settings, Client, RequestFactory
from unittest.mock import patch
from django.urls import path
from django.core.exceptions import PermissionDenied, BadRequest


def forbidden_probe(request):
    raise PermissionDenied('DO-NOT-ECHO-EXCEPTION')


def broken_probe(request):
    raise RuntimeError('DO-NOT-ECHO-EXCEPTION')


def bad_probe(request):
    raise BadRequest('DO-NOT-ECHO-EXCEPTION')


# Test-only URLConf: no public crash endpoint is added to the application.
from bridge.urls import urlpatterns as application_patterns
urlpatterns = [path('error-probe/forbidden/', forbidden_probe),
               path('error-probe/broken/', broken_probe),
               path('error-probe/bad/', bad_probe)] + application_patterns
handler400 = 'awards.errors.bad_request'
handler403 = 'awards.errors.forbidden'
handler404 = 'awards.errors.not_found'
handler500 = 'awards.errors.server_error'


class ErrorIntegrationTests(TestCase):
    @override_settings(ROOT_URLCONF=__name__)
    def test_actual_exception_routing_keeps_codes_and_server_diagnostics(self):
        for debug in (True, False):
            with override_settings(DEBUG=debug):
                client = Client(raise_request_exception=False)
                for suffix, status, heading in (
                    ('forbidden', 403, 'This area is restricted.'),
                    ('bad', 400, 'We couldn’t accept that request.'),
                    ('broken', 500, 'Something went wrong.'),
                ):
                    with self.subTest(debug=debug, status=status):
                        logger = 'django.request'
                        with self.assertLogs(logger, level='WARNING') as logs:
                            response = client.get('/error-probe/' + suffix + '/')
                        self.assertContains(response, heading, status_code=status)
                        self.assertNotIn('DO-NOT-ECHO-EXCEPTION', response.content.decode())
                        self.assertNotIn('/error-probe/', response.content.decode())
                        self.assertContains(response, 'client-rollout.css', status_code=status)
                        if status == 500:
                            self.assertIn('DO-NOT-ECHO-EXCEPTION', '\n'.join(logs.output))

    @override_settings(DEBUG=True, PUBLIC_RATE_LIMIT=1)
    def test_real_rate_limits_and_closed_windows_are_branded(self):
        from awards.models import Edition
        edition = Edition.objects.create(slug='error-integration', label='Synthetic recovery')
        for url in ('/nominate/', '/festival/'):
            self.client.post(url, {})
            response = self.client.post(url, {})
            self.assertContains(response, 'Too many attempts. Please try again in an hour.', status_code=429)
            self.assertContains(response, 'client-rollout.css', status_code=429)
            self.assertEqual(response['Retry-After'], '3600')
        edition.delete()
        response = self.client.post('/nominate/', {})
        self.assertContains(response, 'Nominations are closed until an approved window is configured.', status_code=403)
        self.assertContains(response, 'client-rollout.css', status_code=403)
        self.assertContains(self.client.post('/festival/', {}), 'Festival registration is not configured.', status_code=403)

    @override_settings(DEBUG=True)
    def test_both_login_throttles_have_recovery_and_private_headers(self):
        for url in ('/staff/login/', '/manage/login/'):
            for _ in range(10):
                self.client.post(url, {'username': 'nonexistent-recovery-user', 'password': ''})
            response = self.client.post(url, {})
            self.assertContains(response, 'Too many login attempts. Try again in an hour.', status_code=429)
            self.assertContains(response, 'client-rollout.css', status_code=429)
            self.assertEqual(response['Retry-After'], '3600')
            self.assertIn('no-store', response['Cache-Control'])
            self.assertEqual(response['X-Robots-Tag'], 'noindex, nofollow')

    @override_settings(DEBUG=True)
    def test_unknown_staff_action_is_branded_without_mutation(self):
        from . import test_workflow
        from django.contrib.auth import get_user_model
        test_workflow.NomineeResponseSlice.setUp(self)
        user = get_user_model().objects.create_user('recovery-organiser', is_staff=True, is_superuser=True)
        self.client.force_login(user)
        response = self.client.post(f'/staff/nomination/{self.entry.pk}/', {'action': 'DO-NOT-ECHO-POST'})
        self.assertContains(response, 'Unknown operation', status_code=400)
        self.assertContains(response, 'client-rollout.css', status_code=400)
        self.assertNotIn('DO-NOT-ECHO-POST', response.content.decode())
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.status, 'nominated')

    def test_production_handlers_are_registered_and_database_independent(self):
        from django.urls import get_resolver
        from django.db import connection
        def unavailable(*args, **kwargs):
            raise AssertionError('Recovery queried unavailable database')
        with override_settings(DEBUG=False), connection.execute_wrapper(unavailable):
            for status in (400, 403, 404, 500):
                handler = get_resolver('bridge.urls').resolve_error_handler(status)
                self.assertEqual(handler.__module__, 'awards.errors')
                args = () if status == 500 else (Exception('DO-NOT-ECHO-EXCEPTION'),)
                response = handler(RequestFactory().get('/sensitive-path/'), *args)
                self.assertEqual(response.status_code, status)
                self.assertIn('client-rollout.css', response.content.decode())
                self.assertNotIn('DO-NOT-ECHO', response.content.decode())
                self.assertNotIn('sensitive-path', response.content.decode())

    def test_csrf_rejection_is_database_independent_and_never_echoes_reason(self):
        from django.db import connection
        def unavailable(*args, **kwargs):
            raise AssertionError('Recovery queried unavailable database')
        with connection.execute_wrapper(unavailable):
            response = Client(enforce_csrf_checks=True).post('/nominate/', {'nominee_name': 'DO-NOT-ECHO-POST'})
        self.assertContains(response, 'Your form could not be verified.', status_code=403)
        self.assertNotIn('DO-NOT-ECHO-POST', response.content.decode())
        self.assertIn('no-store', response['Cache-Control'])

    @override_settings(DEBUG=True)
    def test_preview_missing_and_private_links_are_safe_branded_404(self):
        for path in ('/integration-missing-sensitive-value/', '/nominee/integration-invalid-capability/'):
            with self.subTest(private=path.startswith('/nominee/')):
                response = self.client.get(path)
                self.assertContains(response, 'We can’t open that page.', status_code=404)
                self.assertContains(response, 'client-rollout.css', status_code=404)
                self.assertContains(response, 'Local application', status_code=404)
                self.assertNotIn(path, response.content.decode())
                self.assertNotContains(response, 'URLconf', status_code=404)
                if path.startswith('/nominee/'):
                    self.assertIn('no-store', response['Cache-Control'])
                    self.assertEqual(response['X-Robots-Tag'], 'noindex, nofollow')
                    self.assertEqual(response['Referrer-Policy'], 'same-origin')


class ErrorMiddlewareGuardTests(SimpleTestCase):
    # Direct RequestFactory cleanup must not run inside a database TestCase.
    @override_settings(DEBUG=True)
    def test_non_html_and_download_responses_are_not_rewritten(self):
        from awards.errors import PreviewErrorPresentationMiddleware
        from django.http import HttpResponse, JsonResponse, FileResponse
        from io import BytesIO
        for response in (JsonResponse({'error': 'safe'}, status=400),
                         HttpResponse('export-error', status=400, content_type='text/csv'),
                         FileResponse(BytesIO(b'private-bytes'), as_attachment=True, filename='test.txt')):
            original_headers = dict(response.headers)
            result = PreviewErrorPresentationMiddleware(lambda request: response)(RequestFactory().get('/staff/export/'))
            self.assertIs(result, response)
            self.assertEqual(dict(result.headers), original_headers)
            stream = response.file_to_stream if response.streaming else None
            try:
                if response.streaming:
                    self.assertEqual(b''.join(response.streaming_content), b'private-bytes')
            finally:
                response.close()
                self.assertTrue(response.closed)
                if stream is not None:
                    self.assertTrue(stream.closed)
        response = HttpResponse('static missing', status=404)
        result = PreviewErrorPresentationMiddleware(lambda request: response)(RequestFactory().get('/static/missing.css'))
        self.assertEqual(result.content, b'static missing')

