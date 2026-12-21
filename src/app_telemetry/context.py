"""Request-local identity derived only from an explicitly trusted proxy."""

import hashlib
import hmac
import re
from contextvars import ContextVar

from .config import TelemetryConfig

current_user: ContextVar[dict[str, str] | None] = ContextVar("app_current_user", default=None)


def user_from_headers(headers: dict[str, str], config: TelemetryConfig) -> dict[str, str]:
    if not config.trust_proxy_headers or config.identity_mode == "none":
        return {}
    email = headers.get("x-forwarded-email", "").strip().lower()
    if len(email) > 254 or not re.fullmatch(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+", email):
        return {}
    result = {
        "enduser.id": email,
        "enduser.key": hmac.new(
            config.user_hash_key.encode(), email.encode(), hashlib.sha256
        ).hexdigest(),
    }
    if config.identity_mode == "pseudonymous":
        return {"enduser.key": result["enduser.key"]}
    name = headers.get("x-forwarded-preferred-username", "")
    if name and len(name) <= 160 and not any(ord(character) < 32 for character in name):
        result["enduser.name"] = name
    return result
