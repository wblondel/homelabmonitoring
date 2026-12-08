"""Read-only client for the web interface of TP-Link PG2400P powerline adapters.

The protocol (key/value pairs over plain HTTP, MD5 login, session token in ``_t``) was
worked out by https://github.com/MikeeI/tp-link-pg2400p-reverse-engineering and the Home
Assistant integrations built on it. Nothing here writes a setting: the only requests are
login, reading keys, the "lan link speed" query and logout.
"""

import hashlib
import http.client
import time
from urllib.parse import quote, urlencode

# The firmware drops connections when requests arrive back to back.
PACING = 0.5
TIMEOUT = 10

# Device answers (the ERROR= line)
OK = 0
BUSY = (4, 8)  # someone else is signed in, or the session is gone
TRANSIENT = (9, 10)  # out of memory, timeout


class AdapterError(Exception):
    """The adapter could not be read this time."""

    reason = "error"


class Unreachable(AdapterError):
    reason = "unreachable"


class Busy(AdapterError):
    """Someone else is signed in: adapters accept one session at a time."""

    reason = "busy"


class Rejected(AdapterError):
    """Wrong password or locked. Retrying would lock the web interface."""

    reason = "rejected"


class Adapter:
    def __init__(self, address, password):
        self.address = address
        # What the web page sends. It is as good as the password on the wire.
        self._digest = hashlib.md5(password.encode(), usedforsecurity=False).hexdigest()
        self._token = None
        self._last_request = 0.0

    def _request(self, method, path, form=None):
        time.sleep(max(0.0, self._last_request + PACING - time.monotonic()))
        base = f"http://{self.address}"
        headers = {
            # Requests that do not look like the web page's are refused, and without the
            # Content-Type a read is answered with the page itself.
            "User-Agent": "Mozilla/5.0",
            "X-Requested-With": "XMLHttpRequest",
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "text/plain, */*; q=0.01",
            "Origin": base,
            "Referer": base + "/",
        }
        body = None if form is None else urlencode(form)
        connection = http.client.HTTPConnection(self.address, timeout=TIMEOUT)
        try:
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            status, text = response.status, response.read(65536).decode()
        except (OSError, http.client.HTTPException, UnicodeDecodeError) as error:
            # Only the type: the message can quote the path, which holds the token.
            raise Unreachable(type(error).__name__) from None
        finally:
            connection.close()
            self._last_request = time.monotonic()
        lines = text.splitlines()
        if status != 200 or not lines or not lines[0].startswith("ERROR="):
            raise AdapterError(f"unexpected answer, HTTP {status}")
        try:
            code = int(lines[0].removeprefix("ERROR="))
        except ValueError:
            raise AdapterError("unreadable status line") from None
        return code, dict(line.split("=", 1) for line in lines[1:] if "=" in line)

    def _session_path(self, query=""):
        return f"/?_t={quote(self._token, safe='')}" + query

    def login(self):
        code, values = self._request("POST", "/", {"TPLINK.GENERAL.LOGIN_PASSWORD": self._digest})
        if code == OK and values.get("TOKEN"):
            self._token = values["TOKEN"]
        elif code in BUSY:
            raise Busy("another session is open")
        elif code in TRANSIENT:
            raise AdapterError(f"device error {code} at login")
        else:
            # Includes anything unknown: never retry what might be a bad password.
            raise Rejected(f"login refused, device error {code}")

    def logout(self):
        if self._token is None:
            return
        try:
            self._request("POST", self._session_path(), {"COMMAND": "logout"})
        finally:
            self._token = None

    def _check(self, answer):
        code, values = answer
        if code in BUSY:
            raise Busy("session taken over")
        if code != OK:
            raise AdapterError(f"device error {code}")
        return values

    def read(self, *keys):
        values = self._check(
            self._request("GET", self._session_path("".join(f"&{key}=" for key in keys)))
        )
        missing = [key for key in keys if key not in values]
        if missing:
            raise AdapterError(f"no value for {missing[0]}")
        return values

    def link_speeds(self):
        return self._check(
            self._request("POST", self._session_path(), {"COMMAND": "lan link speed"})
        )
