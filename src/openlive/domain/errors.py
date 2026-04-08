from __future__ import annotations


class OpenLiveError(Exception):
    """Base class for domain and protocol errors."""


class ProtocolError(OpenLiveError):
    def __init__(self, code: str, message: str, *, fatal: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.fatal = fatal


class UnauthorizedError(ProtocolError):
    def __init__(self, message: str = "Unauthorized") -> None:
        super().__init__("unauthorized", message, fatal=True)


class ResponseCanceled(OpenLiveError):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason
