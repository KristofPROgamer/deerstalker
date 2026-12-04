"""Authorize the native window's loopback API access without exposing tokens in URLs or logs."""
from __future__ import annotations

import secrets

from starlette.requests import Request
from starlette.responses import JSONResponse


class OwnedDesktop:
    """Supply private credentials only to requests arriving on this launch's owned socket."""

    def __init__(self, app, port: int):
        self.app = app
        self.authority = f"127.0.0.1:{port}"
        self.token = secrets.token_urlsafe(32)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "desktop_session": self}
        await self.app(scope, receive, send)


async def authorize_desktop(request: Request, call_next):
    session = request.scope.get("desktop_session")
    if session is not None and request.headers.get("host") != session.authority:
        return JSONResponse({"detail": "Unexpected desktop host"}, status_code=403)
    if request.url.path.startswith("/api/"):
        if session is None:
            return JSONResponse({"detail": "Start the desktop application to access this API"}, status_code=401)
        origin = request.headers.get("origin")
        if origin is not None and origin != "http://" + session.authority:
            return JSONResponse({"detail": "Unexpected desktop origin"}, status_code=403)
        header = request.headers.get("authorization", "")
        if not header.isascii() or not secrets.compare_digest(header, "Bearer " + session.token):
            return JSONResponse({"detail": "Reopen this view from the desktop application"}, status_code=401)
    response = await call_next(request)
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response
