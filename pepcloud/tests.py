from unittest.mock import Mock, patch

from django.db import OperationalError
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, override_settings

from pepcloud.error_handling import (
    DatabaseResilienceMiddleware,
    page_not_found,
    reset_database_circuit_breaker,
    server_error,
)


@override_settings(
    DEBUG=False,
    DATABASE_CIRCUIT_BREAKER_THRESHOLD=3,
    DATABASE_CIRCUIT_BREAKER_RETRY_SECONDS=5,
    DATABASE_CIRCUIT_BREAKER_MAX_RETRY_SECONDS=60,
)
class ErrorHandlingTests(SimpleTestCase):
    def setUp(self):
        reset_database_circuit_breaker()
        self.factory = RequestFactory()

    def tearDown(self):
        reset_database_circuit_breaker()

    def test_database_error_wait_page_retries_get_automatically(self):
        request = self.factory.get('/admin/')
        middleware = DatabaseResilienceMiddleware(lambda request: HttpResponse())

        with self.assertLogs('pepcloud.error_handling', level='ERROR'):
            response = middleware.process_exception(
                request, OperationalError('offline'))

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response['Retry-After'], '5')
        self.assertContains(response, 'http-equiv="refresh"', status_code=503)
        self.assertContains(response, 'Voltar à tela anterior', status_code=503)
        self.assertNotContains(response, '/login/', status_code=503)

    def test_database_error_does_not_automatically_repeat_post(self):
        request = self.factory.post('/admin/example/add/')
        middleware = DatabaseResilienceMiddleware(lambda request: HttpResponse())

        with self.assertLogs('pepcloud.error_handling', level='ERROR'):
            response = middleware.process_exception(
                request, OperationalError('offline'))

        self.assertEqual(response.status_code, 503)
        self.assertNotContains(response, 'http-equiv="refresh"', status_code=503)
        self.assertContains(response, 'não será reenviado automaticamente', status_code=503)

    def test_open_circuit_rejects_requests_until_a_probe_is_allowed(self):
        request = self.factory.get('/admin/')
        view = Mock(return_value=HttpResponse())
        middleware = DatabaseResilienceMiddleware(view)
        for _ in range(3):
            with self.assertLogs('pepcloud.error_handling', level='ERROR'):
                middleware.process_exception(
                    request, OperationalError('offline'))

        response = middleware(request)

        self.assertEqual(response.status_code, 503)
        view.assert_not_called()

    @patch('pepcloud.error_handling._check_database_connection')
    def test_database_unavailable_during_middleware_error_returns_wait_page(
        self, check_database,
    ):
        check_database.side_effect = OperationalError('offline')
        middleware = DatabaseResilienceMiddleware(
            lambda request: HttpResponse(status=500))

        with self.assertLogs('pepcloud.error_handling', level='ERROR'):
            response = middleware(self.factory.get('/login/'))

        self.assertEqual(response.status_code, 503)
        self.assertContains(response, 'Estamos restabelecendo a conexão', status_code=503)

    @patch('pepcloud.error_handling._check_database_connection')
    def test_all_http_500_responses_use_the_standard_error_page(
        self, check_database,
    ):
        middleware = DatabaseResilienceMiddleware(
            lambda request: HttpResponse('private error detail', status=500))

        with self.assertLogs('pepcloud.error_handling', level='ERROR'):
            response = middleware(self.factory.get('/'))

        self.assertEqual(response.status_code, 500)
        self.assertContains(response, 'Ocorreu um erro inesperado', status_code=500)
        self.assertNotContains(response, 'private error detail', status_code=500)

    def test_unexpected_error_has_generic_server_error_page(self):
        response = server_error(self.factory.get('/'))

        self.assertEqual(response.status_code, 500)
        self.assertContains(response, 'Ocorreu um erro inesperado', status_code=500)

    def test_unexpected_json_error_has_generic_response(self):
        response = server_error(
            self.factory.get('/', HTTP_ACCEPT='application/json'))

        self.assertEqual(response.status_code, 500)
        self.assertEqual(response['Content-Type'], 'application/json')
        self.assertNotContains(response, 'Traceback', status_code=500)

    def test_not_found_uses_the_styled_html_page(self):
        response = page_not_found(self.factory.get('/missing/'), Exception())

        self.assertEqual(response.status_code, 404)
        self.assertContains(response, 'Não encontramos esta página', status_code=404)
        self.assertContains(response, 'Voltar à tela anterior', status_code=404)
        self.assertNotContains(response, '/login/', status_code=404)

    def test_server_error_page_keeps_back_navigation_without_login_link(self):
        response = server_error(self.factory.get('/admin/'))

        self.assertEqual(response.status_code, 500)
        self.assertContains(response, 'Voltar à tela anterior', status_code=500)
        self.assertNotContains(response, '/login/', status_code=500)

    def test_not_found_json_request_gets_json_response(self):
        response = page_not_found(
            self.factory.get('/missing/', HTTP_ACCEPT='application/json'),
            Exception(),
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response['Content-Type'], 'application/json')
