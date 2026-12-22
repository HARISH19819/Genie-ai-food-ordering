"""Domain exception hierarchy decoupled from HTTP transport details."""

from __future__ import annotations


class AppError(Exception):
    """Base application error carrying a safe client-facing error code."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "app_error",
        status_code: int = 400,
        details: dict[str, object] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details


class AuthenticationError(AppError):
    """Raised when credentials or bearer tokens are missing, invalid, or expired."""

    def __init__(self, message: str = "Authentication failed.", *, code: str = "unauthorized") -> None:
        super().__init__(message, code=code, status_code=401)


class ConflictError(AppError):
    """Raised on resource conflicts such as duplicate email registration."""

    def __init__(
        self,
        message: str = "Resource conflict.",
        *,
        code: str = "conflict",
        details: dict[str, object] | None = None,
    ) -> None:
        super().__init__(message, code=code, status_code=409, details=details)


class NotFoundError(AppError):
    """Raised when a requested resource does not exist."""

    def __init__(self, message: str = "Resource not found.", *, code: str = "not_found") -> None:
        super().__init__(message, code=code, status_code=404)


class ForbiddenError(AppError):
    """Raised when an authenticated user attempts a forbidden operation."""

    def __init__(self, message: str = "Forbidden.", *, code: str = "forbidden") -> None:
        super().__init__(message, code=code, status_code=403)


class DomainValidationError(AppError):
    """Raised when input violates a business/domain validation rule."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "validation_error",
        details: dict[str, object] | None = None,
    ) -> None:
        super().__init__(message, code=code, status_code=422, details=details)


class ServiceUnavailableError(AppError):
    """Raised when a required external service or API key is unavailable."""

    def __init__(
        self,
        message: str = "Required service is currently unavailable.",
        *,
        code: str = "service_unavailable",
        details: dict[str, object] | None = None,
    ) -> None:
        super().__init__(message, code=code, status_code=503, details=details)
