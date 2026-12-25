import logging
import time

logger = logging.getLogger('newchisan.request')

_FN_EXTRA = {'function_name': 'RequestLoggingMiddleware.__call__'}


class RequestLoggingMiddleware:
    """Log HTTP request/response lifecycle with elapsed_ms using structured level-split loggers."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        start_perf = time.perf_counter()
        user_id = getattr(getattr(request, 'user', None), 'id', None)
        logger.info(
            'Incoming request method=%s path=%s user_id=%s',
            request.method,
            request.path,
            user_id,
            extra=_FN_EXTRA,
        )
        try:
            response = self.get_response(request)
        except Exception:
            elapsed_ms = (time.perf_counter() - start_perf) * 1000.0
            logger.exception(
                'Unhandled exception during request method=%s path=%s elapsed_ms=%.2f',
                request.method,
                request.path,
                elapsed_ms,
                extra=_FN_EXTRA,
            )
            raise

        elapsed_ms = (time.perf_counter() - start_perf) * 1000.0
        resolved_user_id = getattr(getattr(request, 'user', None), 'id', None)
        status_code = response.status_code
        if status_code >= 500:
            logger.error(
                'Request failed method=%s path=%s status=%s user_id=%s elapsed_ms=%.2f',
                request.method,
                request.path,
                status_code,
                resolved_user_id,
                elapsed_ms,
                extra=_FN_EXTRA,
            )
        elif status_code >= 400:
            logger.warning(
                'Request rejected method=%s path=%s status=%s user_id=%s elapsed_ms=%.2f',
                request.method,
                request.path,
                status_code,
                resolved_user_id,
                elapsed_ms,
                extra=_FN_EXTRA,
            )
        else:
            logger.info(
                'Request completed method=%s path=%s status=%s user_id=%s elapsed_ms=%.2f',
                request.method,
                request.path,
                status_code,
                resolved_user_id,
                elapsed_ms,
                extra=_FN_EXTRA,
            )
        return response
