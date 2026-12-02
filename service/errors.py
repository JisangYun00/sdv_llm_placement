"""The one exception the service raises; `kind` is what logs and the manager branch on."""


class CallError(Exception):
    def __init__(self, kind: str, detail: str = "") -> None:
        super().__init__(detail or kind)
        self.kind = kind


# Cloud budget failures stop the whole condition instead of falling back or counting as errors.
QUOTA_KINDS = ("quota_guard", "http_429")
