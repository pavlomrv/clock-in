"""Minimal stdlib HTTP/JSON transport with structured errors."""

import contextlib
import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from typing import Any, Protocol


class HttpError(Exception):
    """Raised when an HTTP request fails or returns a non-2xx status."""

    def __init__(self, status_code: int, url: str, message: str, body: str = "") -> None:
        self.status_code = status_code
        self.url = url
        self.message = message
        self.body = body
        super().__init__(f"HTTP {status_code} for {url}: {message}")


class HttpTransport(Protocol):
    """Protocol implemented by HTTP clients for easy unit-test substitution."""

    def request_json(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, Any] | None = None,
        body: Any | None = None,
    ) -> Any:
        """Perform an HTTP request and return decoded JSON (or None for empty bodies)."""


class UrllibJsonClient:
    """Zero-dependency HTTP/JSON client backed by urllib.request."""

    def __init__(self, *, timeout_seconds: float = 15.0) -> None:
        self._timeout_seconds = timeout_seconds

    def request_json(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, Any] | None = None,
        body: Any | None = None,
    ) -> Any:
        full_url = _append_query_params(url, params)
        req_headers = {
            "Accept": "application/json",
            "User-Agent": "clock-in/0.1.0",
        }
        if headers:
            req_headers.update(headers)

        payload_bytes: bytes | None = None
        if body is not None:
            payload_bytes = json.dumps(body).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")

        request = urllib.request.Request(
            full_url,
            data=payload_bytes,
            headers=req_headers,
            method=method.upper(),
        )

        try:
            with urllib.request.urlopen(request, timeout=self._timeout_seconds) as response:
                raw = response.read()
                if not raw:
                    return None
                return json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            error_body = ""
            with contextlib.suppress(OSError):
                error_body = exc.read().decode("utf-8", errors="replace")[:500]
            raise HttpError(exc.code, full_url, exc.reason or "HTTP error", error_body) from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            reason = getattr(exc, "reason", exc)
            raise HttpError(0, full_url, str(reason)) from exc
        except json.JSONDecodeError as exc:
            raise HttpError(0, full_url, f"Invalid JSON response: {exc}") from exc


def _append_query_params(url: str, params: Mapping[str, Any] | None) -> str:
    if not params:
        return url
    filtered = [(k, v) for k, v in params.items() if v is not None]
    if not filtered:
        return url
    parsed = urllib.parse.urlsplit(url)
    existing = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    merged = existing + [(str(k), str(v)) for k, v in filtered]
    new_query = urllib.parse.urlencode(merged)
    return urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, new_query, parsed.fragment)
    )
