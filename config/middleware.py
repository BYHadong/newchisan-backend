import logging

logger = logging.getLogger('newchisan.request')


class RequestLoggingMiddleware:
    """Log HTTP request/response lifecycle using level-split loggers."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user_id = getattr(getattr(request, 'user', None), 'id', None)
        logger.info(
            'Incoming request method=%s path=%s user_id=%s',
            request.method,
            request.path,
            user_id,
        )
        try:
            response = self.get_response(request)
        except Exception:
            logger.exception(
                'Unhandled exception during request method=%s path=%s',
                request.method,
                request.path,
            )
            raise

        resolved_user_id = getattr(getattr(request, 'user', None), 'id', None)
        status_code = response.status_code
        if status_code >= 500:
            logger.error(
                'Request failed method=%s path=%s status=%s user_id=%s',
                request.method,
                request.path,
                status_code,
                resolved_user_id,
            )
        elif status_code >= 400:
            logger.warning(
                'Request rejected method=%s path=%s status=%s user_id=%s',
                request.method,
                request.path,
                status_code,
                resolved_user_id,
            )
        else:
            logger.info(
                'Request completed method=%s path=%s status=%s user_id=%s',
                request.method,
                request.path,
                status_code,
                resolved_user_id,
            )
        return response
