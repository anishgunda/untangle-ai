class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, headers: dict[str, str] | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.headers = headers or {}


def unauthorized() -> ApiError:
    return ApiError(401, "unauthenticated", "Sign in or start an interactive demo to continue.")


def missing(resource: str) -> ApiError:
    return ApiError(404, "not_found", f"{resource} could not be found.")
