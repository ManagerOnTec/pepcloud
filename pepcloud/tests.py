from unittest.mock import Mock, patch

from django.db import OperationalError
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings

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


class AdminClearAllFiltersTests(SimpleTestCase):
    def setUp(self):
        from types import SimpleNamespace
        from django.contrib.messages.storage.fallback import FallbackStorage
        from django.test import RequestFactory
        from pepcloud.admin_filters_middleware import AdminFiltrosSessaoMiddleware

        self.factory = RequestFactory()
        self.middleware_class = AdminFiltrosSessaoMiddleware
        self.user = SimpleNamespace(is_authenticated=True, is_staff=True)
        self.FallbackStorage = FallbackStorage

    def _request(self, path, query=''):
        request = self.factory.get(path + query)
        request.user = self.user
        request.session = {
            'admin_filtros:admin_faturas.prefatura': 'status=A&q=texto',
        }
        request._messages = self.FallbackStorage(request)
        return request

    def test_clear_link_request_deletes_saved_filters_for_that_screen(self):
        path = '/admin/admin_faturas/prefatura/'
        request = self._request(path, '?limpar_filtros=1')
        middleware = self.middleware_class(lambda req: HttpResponse())

        response = middleware(request)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], path)
        self.assertNotIn('admin_filtros:admin_faturas.prefatura', request.session)

    def test_clear_link_only_clears_current_changelist_session(self):
        path = '/admin/admin_faturas/prefatura/'
        request = self._request(path, '?limpar_filtros=1')
        request.session['admin_filtros:admin_faturas.fatura'] = 'status=I'
        middleware = self.middleware_class(lambda req: HttpResponse())

        middleware(request)

        self.assertNotIn('admin_filtros:admin_faturas.prefatura', request.session)
        self.assertEqual(
            request.session['admin_filtros:admin_faturas.fatura'], 'status=I')

    def test_resolve_failure_does_not_break_non_changelist_admin_pages(self):
        request = self._request('/admin/login/', '?limpar_filtros=1')
        middleware = self.middleware_class(lambda req: HttpResponse('ok'))

        response = middleware(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b'ok')


@override_settings(STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class AdminClearAllFiltersRenderingTests(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model

        self.user = get_user_model().objects.create_superuser(
            username='clear-filters-test', password='teste',
            email='clear-filters@example.com')
        self.client.force_login(self.user)

    def test_global_clear_is_available_on_admin_without_top_dashboard(self):
        response = self.client.get(
            '/admin/admin_relatorios/gerenciadorrelatoriogeral/?status=A')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Limpar Todos os Filtros')
        self.assertContains(response, '?limpar_filtros=1')

    def test_global_clear_is_available_on_admin_with_top_dashboard(self):
        response = self.client.get('/admin/admin_relatorios/relatorio/?pdf_ativo=I')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Limpar Todos os Filtros')
        self.assertContains(response, '?limpar_filtros=1')
