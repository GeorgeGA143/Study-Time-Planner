from typing import Any


class ServiceError(Exception):
    def __init__(self, message: str = "", payload: dict[str, Any] | None = None):
        super().__init__(message)
        self.payload = payload


class NotFoundError(ServiceError): ...
class ConflictError(ServiceError): ...
class ForbiddenError(ServiceError): ...