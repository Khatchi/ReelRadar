import logging
from typing import Any

from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

logger = logging.getLogger(__name__)

STATUS_CODE_MAP: dict[int, str] = {
    status.HTTP_400_BAD_REQUEST: "validation_error",
    status.HTTP_401_UNAUTHORIZED: "authentication_failed",
    status.HTTP_403_FORBIDDEN: "permission_denied",
    status.HTTP_404_NOT_FOUND: "not_found",
    status.HTTP_405_METHOD_NOT_ALLOWED: "method_not_allowed",
    status.HTTP_409_CONFLICT: "conflict",
    status.HTTP_429_TOO_MANY_REQUESTS: "throttled",
    status.HTTP_503_SERVICE_UNAVAILABLE: "service_unavailable",
}


def _extract_error_code(exc: Exception, status_code: int) -> str:
    if isinstance(exc, ValidationError):
        return "validation_error"
    if isinstance(exc, APIException):
        code = exc.get_codes()
        if isinstance(code, str) and code:
            return code
    return STATUS_CODE_MAP.get(status_code, "error")


def custom_exception_handler(exc: Exception, context: dict[str, Any]) -> Response:
    """
    Format every API error into a consistent JSON envelope:
    {"error": {"code": ..., "message": ..., "details": ...}}
    """
    response = drf_exception_handler(exc, context)

    request = context.get("request")
    path = getattr(request, "path", "-")
    method = getattr(request, "method", "-")

    if response is None:
        logger.exception("Unhandled exception method=%s path=%s", method, path, exc_info=exc)
        return Response(
            {
                "error": {
                    "code": "internal_server_error",
                    "message": "An unexpected error occurred.",
                    "details": None,
                }
            },
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    code = _extract_error_code(exc, response.status_code)
    log_fn = logger.error if response.status_code >= 500 else logger.warning
    log_fn(
        "API error method=%s path=%s status=%s code=%s",
        method,
        path,
        response.status_code,
        code,
    )
    data = response.data

    if isinstance(exc, ValidationError):
        message = "Invalid input."
        details: Any = data
    elif isinstance(data, dict) and "detail" in data and len(data) == 1:
        message = str(data["detail"])
        details = None
    elif isinstance(data, dict) and "detail" in data:
        message = str(data["detail"])
        details = {k: v for k, v in data.items() if k != "detail"}
    elif isinstance(data, list) and data:
        message = str(data[0])
        details = data if len(data) > 1 else None
    else:
        message = "Request failed."
        details = data

    response.data = {
        "error": {
            "code": code,
            "message": message,
            "details": details,
        }
    }
    return response
