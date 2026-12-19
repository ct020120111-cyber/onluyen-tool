"""Resilient HTTP client wrapper with timeouts, bounded response sizes, and retry backoff.

Public interface:
- ``HttpErrorResult``: structured HTTP/transport exception preserving status and scrubbed body.
- ``http_request(url, method='GET', headers=None, data=None, json_body=None, timeout=15.0,
                retries=2, backoff_base=0.6, max_bytes=16*1024*1024)`` -> ``(status, headers, body_bytes)``
- ``http_get_json(...)`` / ``http_post_json(...)``
- ``local_ipv4_addresses()``: non-loopback host IPv4 list.
"""

from __future__ import annotations

import json
import socket
import ssl
import time
import urllib.parse
from dataclasses import dataclass
from typing import Any, Mapping
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .redact import redact_message

DEFAULT_USER_AGENT = "OnLuyenStudio/3.0"
DEFAULT_MAX_BYTES = 16 * 1024 * 1024


@dataclass
class HttpResponse:
    """Structured HTTP response wrapper."""

    status: int
    headers: dict[str, str]
    body: bytes
    url: str

    def text(self, encoding: str = "utf-8") -> str:
        return self.body.decode(encoding, errors="replace")

    def json(self) -> Any:
        raw = self.text()
        return json.loads(raw) if raw.strip() else {}


class NetError(RuntimeError):
    """Structured transport or HTTP failure with scrubbed context."""

    def __init__(self, message: str, status: int = 0, retry_after: float | None = None, body_preview: str = "") -> None:
        super().__init__(redact_message(message))
        self.status = int(status)
        self.retry_after = retry_after
        self.body_preview = redact_message(body_preview[:300])


_SSL_CTX_CACHE: ssl.SSLContext | None = None


def _default_ssl_context() -> ssl.SSLContext | None:
    """Build an SSL context preferring ``certifi`` CA bundle when available (Android/Chaquopy safe)."""
    global _SSL_CTX_CACHE
    if _SSL_CTX_CACHE is not None:
        return _SSL_CTX_CACHE
    try:
        import certifi

        _SSL_CTX_CACHE = ssl.create_default_context(cafile=certifi.where())
        return _SSL_CTX_CACHE
    except Exception:
        return None


def _read_bounded(resp: Any, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        block = resp.read(65536)
        if not block:
            break
        total += len(block)
        if total > max_bytes:
            raise NetError(f"Response exceeded limit of {max_bytes} bytes", status=getattr(resp, "status", 0))
        chunks.append(block)
    return b"".join(chunks)


def http_request(
    url: str,
    method: str = "GET",
    headers: Mapping[str, str] | None = None,
    data: bytes | None = None,
    json_body: Any | None = None,
    timeout: float = 15.0,
    retries: int = 2,
    backoff_base: float = 0.5,
    max_bytes: int = DEFAULT_MAX_BYTES,
    ssl_context: ssl.SSLContext | None = None,
) -> HttpResponse:
    """Perform HTTP(S) request using stdlib with TLS verification, size cap, and exponential backoff."""
    req_headers: dict[str, str] = {"User-Agent": DEFAULT_USER_AGENT}
    if headers:
        req_headers.update({str(k): str(v) for k, v in headers.items()})

    payload_bytes = data
    if json_body is not None:
        payload_bytes = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json; charset=utf-8")

    parsed = urllib.parse.urlsplit(str(url or ""))
    if parsed.scheme not in ("http", "https"):
        raise NetError(f"Unsupported URL scheme: {parsed.scheme!r}")

    effective_ctx = ssl_context if ssl_context is not None else (_default_ssl_context() if parsed.scheme == "https" else None)

    last_exc: Exception | None = None
    attempts = max(1, int(retries))
    for attempt in range(attempts):
        req = Request(url, data=payload_bytes, headers=req_headers, method=method.upper())
        try:
            with urlopen(req, timeout=float(timeout), context=effective_ctx) as resp:
                body = _read_bounded(resp, int(max_bytes))
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                return HttpResponse(
                    status=int(getattr(resp, "status", 200)),
                    headers=resp_headers,
                    body=body,
                    url=resp.geturl(),
                )
        except HTTPError as exc:
            last_exc = exc
            raw_err = ""
            try:
                raw_err = exc.read(1024).decode("utf-8", errors="replace")
            except Exception:
                pass
            retry_after: float | None = None
            try:
                ra = exc.headers.get("Retry-After") if exc.headers else None
                if ra:
                    retry_after = float(ra)
            except (TypeError, ValueError):
                retry_after = None

            if exc.code in (429, 500, 502, 503, 504) and attempt + 1 < attempts:
                wait_sec = min(10.0, retry_after if retry_after is not None else backoff_base * (2**attempt))
                time.sleep(wait_sec)
                continue
            raise NetError(
                f"HTTP {exc.code} calling {parsed.netloc}{parsed.path}",
                status=int(exc.code),
                retry_after=retry_after,
                body_preview=raw_err,
            ) from exc
        except (URLError, TimeoutError, socket.timeout, OSError) as exc:
            last_exc = exc
            if attempt + 1 < attempts:
                time.sleep(min(8.0, backoff_base * (2**attempt)))
                continue
            raise NetError(f"Network error calling {parsed.netloc}: {type(exc).__name__}") from exc

    raise NetError(f"Request failed after {attempts} attempts: {last_exc}")


def http_get_json(url: str, timeout: float = 12.0, **kwargs: Any) -> Any:
    """GET JSON helper returning parsed JSON payload."""
    return http_request(url, method="GET", timeout=timeout, **kwargs).json()


def http_post_json(url: str, body: Any, timeout: float = 15.0, **kwargs: Any) -> HttpResponse:
    """POST JSON helper returning full ``HttpResponse``."""
    return http_request(url, method="POST", json_body=body, timeout=timeout, **kwargs)


def local_ipv4_addresses() -> list[str]:
    """Return sorted non-loopback IPv4 addresses available on this host."""
    addresses: set[str] = set()
    try:
        for item in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            value = str(item[4][0])
            if value and not value.startswith("127."):
                addresses.add(value)
    except OSError:
        pass
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 80))
            value = str(probe.getsockname()[0])
            if value and not value.startswith("127."):
                addresses.add(value)
    except OSError:
        pass
    return sorted(addresses)
