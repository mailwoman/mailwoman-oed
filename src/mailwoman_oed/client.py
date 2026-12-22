"""Zero-dependency HTTP client for a self-hosted Mailwoman server."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any

DEFAULT_MAILWOMAN_URL = "http://localhost:9895"


class MailwomanHTTPError(RuntimeError):
    """Raised when Mailwoman returns an HTTP error or transport failure."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload


class MailwomanClient:
    """Minimal stdlib HTTP client for Mailwoman `GET /health` and `POST /geocode`."""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        api_key: str | None = None,
        timeout: float = 30.0,
        profile: str = "functional",
    ) -> None:
        resolved_url = base_url or os.environ.get("MAILWOMAN_URL") or DEFAULT_MAILWOMAN_URL
        self.base_url = resolved_url.strip().rstrip("/")
        raw_key = api_key if api_key is not None else os.environ.get("MAILWOMAN_API_KEY")
        self.api_key = raw_key.strip() if raw_key and raw_key.strip() else None
        self.timeout = timeout
        self.profile = profile

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        if self.api_key:
            headers["X-API-Key"] = self.api_key
        return headers

    def _request_json(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url=url, data=data, headers=self._headers(), method=method)

        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            raw_err = exc.read().decode("utf-8", errors="replace")
            parsed_err: dict[str, Any] | None = None
            try:
                candidate = json.loads(raw_err)
                if isinstance(candidate, dict):
                    parsed_err = candidate
            except json.JSONDecodeError:
                pass
            detail = (
                f"{parsed_err.get('error')}: {parsed_err.get('detail')}"
                if parsed_err and parsed_err.get("detail")
                else (str(parsed_err.get("error")) if parsed_err else raw_err or exc.reason)
            )
            raise MailwomanHTTPError(
                f"HTTP {exc.code} from {path}: {detail}",
                status_code=exc.code,
                payload=parsed_err,
            ) from exc
        except urllib.error.URLError as exc:
            raise MailwomanHTTPError(f"Failed to reach {url}: {exc.reason}") from exc

        try:
            decoded = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise MailwomanHTTPError(f"Invalid JSON from {path}: {exc}") from exc

        if not isinstance(decoded, dict):
            raise MailwomanHTTPError(f"Unexpected non-object JSON response from {path}")
        return decoded

    def health(self) -> dict[str, Any]:
        """Call `GET /health` to verify the Mailwoman server is reachable."""
        return self._request_json("GET", "/health")

    def geocode(self, address: str) -> dict[str, Any]:
        """Call `POST /geocode` for one address string."""
        body: dict[str, Any] = {"address": address}
        if self.profile != "functional":
            body["profile"] = self.profile
        return self._request_json("POST", "/geocode", body)
