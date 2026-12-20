"""Restrict stdlib requests to HTTP services and keep credentials on their origin."""
from __future__ import annotations

from http.client import HTTPMessage, HTTPResponse
from typing import IO, cast
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


def origin(url: str) -> tuple[str, str, int]:
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None:
        raise ValueError("Expected an HTTP or HTTPS endpoint without embedded credentials")
    port = parsed.port if parsed.port is not None else (443 if parsed.scheme == "https" else 80)
    return parsed.scheme, parsed.hostname, port


class SameOrigin(HTTPRedirectHandler):
    def redirect_request(
        self, req: Request, fp: IO[bytes], code: int, msg: str, headers: HTTPMessage, newurl: str
    ) -> Request | None:
        if origin(req.full_url) != origin(newurl):
            raise ValueError("Cross-origin redirect blocked. Configure the destination URL directly.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_http(request: Request | str, *, timeout: float) -> HTTPResponse:
    origin(request if isinstance(request, str) else request.full_url)
    return cast(HTTPResponse, build_opener(SameOrigin()).open(request, timeout=timeout))
