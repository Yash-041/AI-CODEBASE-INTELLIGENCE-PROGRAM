class AppError(Exception):
    """An error with a stable code and a message that is safe to show the user."""

    def __init__(self, status: int, code: str, message: str, *, retry_after: int | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.retry_after = retry_after


class TransientError(AppError):
    """A provider or network failure that is worth retrying."""


def not_found(what: str) -> AppError:
    return AppError(404, "not_found", f"{what} not found.")
