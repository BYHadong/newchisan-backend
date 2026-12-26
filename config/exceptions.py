import logging

from rest_framework.views import exception_handler as drf_exception_handler

logger = logging.getLogger('newchisan.api')


def _resolve_function_name(context: dict) -> str:
    view = context.get('view')
    request = context.get('request')
    view_name = view.__class__.__name__ if view is not None else 'DRF'
    method = getattr(request, 'method', None)
    if method:
        return f'{view_name}.{method.lower()}'
    return view_name


def custom_exception_handler(exc, context):
    """Log handled DRF 4xx errors at warning and unhandled/5xx exceptions at error."""
    response = drf_exception_handler(exc, context)
    request = context.get('request')
    path = getattr(request, 'path', '')
    method = getattr(request, 'method', '')
    user_id = getattr(getattr(request, 'user', None), 'id', None)
    fn_name = _resolve_function_name(context)
    extra = {'function_name': fn_name}

    if response is None:
        logger.error(
            'Unhandled API exception method=%s path=%s user_id=%s exc_type=%s detail=%s',
            method,
            path,
            user_id,
            type(exc).__name__,
            exc,
            exc_info=True,
            extra=extra,
        )
        return None

    status_code = response.status_code
    if status_code >= 500:
        logger.error(
            'API error response method=%s path=%s status=%s user_id=%s exc_type=%s detail=%s',
            method,
            path,
            status_code,
            user_id,
            type(exc).__name__,
            response.data,
            extra=extra,
        )
    elif status_code >= 400:
        logger.warning(
            'API exception handled method=%s path=%s status=%s user_id=%s exc_type=%s detail=%s',
            method,
            path,
            status_code,
            user_id,
            type(exc).__name__,
            response.data,
            extra=extra,
        )
    return response
