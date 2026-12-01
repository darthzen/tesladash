"""Device enrollment: only a browser that visited the one-time enrollment link
can load the dashboard and its data.

/enroll/<token> sets a signed, HttpOnly, year-long cookie and redirects to /.
The token works once per server process (in-memory), and rotating it in the
Secret closes enrollment for good. Rotating the session key revokes every
enrolled browser. Neither value is ever logged.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time

COOKIE = "tesladash_device"
LIFETIME_S = 365 * 24 * 3600


class Enroller:
    def __init__(self, session_key: str | None, enroll_token: str | None):
        self.enabled = bool(session_key and enroll_token)
        self._key = (session_key or "").encode()
        self._token = enroll_token or ""
        self._used = False

    def _sign(self, payload: str) -> str:
        return hmac.new(self._key, payload.encode(), hashlib.sha256).hexdigest()

    def mint(self, now: float | None = None) -> str:
        exp = int((now or time.time()) + LIFETIME_S)
        payload = f"{exp}.{secrets.token_hex(8)}"
        return f"{payload}.{self._sign(payload)}"

    def valid(self, cookie: str | None, now: float | None = None) -> bool:
        if not self.enabled:
            return True  # no secrets configured: open (tests, local dev)
        if not cookie or cookie.count(".") != 2:
            return False
        exp, dev, sig = cookie.split(".")
        if not hmac.compare_digest(sig, self._sign(f"{exp}.{dev}")):
            return False
        return exp.isdigit() and int(exp) > (now or time.time())

    def redeem(self, token: str) -> str | None:
        """Return a fresh cookie value if `token` is the unused enrollment token."""
        if not self.enabled or self._used or not hmac.compare_digest(token, self._token):
            return None
        self._used = True
        return self.mint()
