import logging
import threading
import time

from django.conf import settings
from django.db import DatabaseError, connection
from django.http import HttpResponse, JsonResponse
from django.template.loader import render_to_string


logger = logging.getLogger(__name__)


class DatabaseCircuitBreaker:
    def __init__(self):
        self._lock = threading.Lock()
        self._failures = 0
        self._open_until = 0
        self._probe_in_progress = False
        self._open_count = 0

    def allow_request(self):
        with self._lock:
            if not self._open_until:
                return True
            if time.monotonic() < self._open_until:
                return False
            if self._probe_in_progress:
                return False
            self._probe_in_progress = True
            return None

    def record_failure(self):
        threshold = settings.DATABASE_CIRCUIT_BREAKER_THRESHOLD
        with self._lock:
            self._probe_in_progress = False
            self._failures += 1
            if self._failures >= threshold or self._open_until:
                self._open_count += 1
                delay = min(
                    settings.DATABASE_CIRCUIT_BREAKER_RETRY_SECONDS
                    * (2 ** (self._open_count - 1)),
                    settings.DATABASE_CIRCUIT_BREAKER_MAX_RETRY_SECONDS,
                )
                self._open_until = time.monotonic() + delay
                self._failures = 0

    def record_success(self):
        with self._lock:
            self._failures = 0
            self._open_until = 0
            self._probe_in_progress = False
            self._open_count = 0


database_circuit_breaker = DatabaseCircuitBreaker()


def _check_database_connection():
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")


def _wait_response(request):
    retry_seconds = settings.DATABASE_CIRCUIT_BREAKER_RETRY_SECONDS
    if "application/json" in request.headers.get("Accept", ""):
        response = JsonResponse(
            {
                "ok": False,
                "erro": (
                    "O sistema está temporariamente indisponível. "
                    "Tente novamente em alguns instantes."
                ),
                "retry_after": retry_seconds,
            },
            status=503,
        )
    else:
        response = HttpResponse(
            render_to_string(
                "errors/503.html",
                {
                    "auto_retry": request.method in {"GET", "HEAD"},
                    "retry_seconds": retry_seconds,
                    "retry_url": request.get_full_path(),
                },
            ),
            status=503,
        )
    response["Retry-After"] = str(retry_seconds)
    response["Cache-Control"] = "no-store"
    return response


def server_error(request):
    if "application/json" in request.headers.get("Accept", ""):
        response = JsonResponse(
            {
                "ok": False,
                "erro": (
                    "Ocorreu um erro inesperado. Tente novamente mais tarde."
                ),
            },
            status=500,
        )
    else:
        response = HttpResponse(
            render_to_string(
                "errors/500.html",
                {
                    "can_retry": request.method in {"GET", "HEAD"},
                    "retry_url": request.get_full_path(),
                },
            ),
            status=500,
        )
    response["Cache-Control"] = "no-store"
    return response


def page_not_found(request, exception):
    if "application/json" in request.headers.get("Accept", ""):
        response = JsonResponse(
            {
                "ok": False,
                "erro": "A página solicitada não foi encontrada.",
            },
            status=404,
        )
    else:
        response = HttpResponse(
            render_to_string("errors/404.html"),
            status=404,
        )
    response["Cache-Control"] = "no-store"
    return response


class DatabaseResilienceMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        allowed = database_circuit_breaker.allow_request()
        if allowed is False:
            return _wait_response(request)
        if allowed is None:
            try:
                _check_database_connection()
            except DatabaseError:
                logger.exception("Database circuit-breaker probe failed")
                database_circuit_breaker.record_failure()
                return _wait_response(request)
            database_circuit_breaker.record_success()

        response = self.get_response(request)
        if response.status_code == 500:
            try:
                _check_database_connection()
            except DatabaseError:
                logger.exception("Database unavailable while handling HTTP 500")
                database_circuit_breaker.record_failure()
                return _wait_response(request)
            logger.error(
                "Request returned HTTP 500: %s %s",
                request.method,
                request.path,
            )
            return server_error(request)
        elif response.status_code < 500:
            database_circuit_breaker.record_success()
        return response

    def process_exception(self, request, exception):
        if isinstance(exception, DatabaseError):
            logger.error(
                "Database error while handling request: %s",
                exception,
                exc_info=(
                    type(exception),
                    exception,
                    exception.__traceback__,
                ),
            )
            database_circuit_breaker.record_failure()
            return _wait_response(request)
        return None


def reset_database_circuit_breaker():
    database_circuit_breaker.record_success()
