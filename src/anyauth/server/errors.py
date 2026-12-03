class APIError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, *, request_id=None):
        self.code, self.message, self.status = code, message, status
        self.request_id = request_id
        super().__init__(message)


def require(condition, code, message, status=400):
    if not condition:
        raise APIError(code, message, status)
