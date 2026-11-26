"""The error envelope, and the mapping from domain failures onto it."""

from api.exceptions.handlers import (
    ApiError,
    NotFoundError,
    UnavailableError,
    ValidationFailedError,
    register_exception_handlers,
)

__all__ = [
    "ApiError",
    "NotFoundError",
    "UnavailableError",
    "ValidationFailedError",
    "register_exception_handlers",
]
