"""Domain errors. Their messages are safe to show to the user; stack traces never are."""


class AppError(Exception):
    status_code = 400
    code = "app_error"

    def __init__(self, message: str, *, code: str | None = None, status_code: int | None = None):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        if status_code:
            self.status_code = status_code


class NotFound(AppError):
    status_code = 404
    code = "not_found"


class InvalidState(AppError):
    status_code = 409
    code = "invalid_state"


class ConfigError(AppError):
    status_code = 503
    code = "not_configured"


class ProviderError(AppError):
    """An external service (LLM, scholarly API) failed after limited retries."""
    status_code = 502
    code = "provider_error"


class LLMOutputError(AppError):
    status_code = 502
    code = "llm_output_invalid"


class UploadError(AppError):
    status_code = 422
    code = "upload_rejected"
