"""Report rejected tool inputs in the model-facing response format."""


class WebWriteRejected(ValueError):
    def __init__(self, message: str, *, code: str = "invalid_arguments", details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = {} if details is None else details

    def observation(self) -> dict:
        return {"ok": False, "error": self.code, **self.details, "message": str(self)}
