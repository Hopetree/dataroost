"""Static hosting: admin SPA, sync SDK artifacts and user HTML apps."""

from __future__ import annotations

import mimetypes
import re
from pathlib import Path

from starlette.requests import Request
from starlette.responses import FileResponse, RedirectResponse, Response
from starlette.routing import Route

from ..domain.collections import COLLECTION_NAME_RE
from .common import resolve_apps_origin

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
ADMIN_DIR = WEB_DIR / "admin"
SDK_DIR = WEB_DIR / "sdk"
SDK_FILES = {"dataroost-sync.esm.js", "dataroost-sync.iife.js"}
APP_NAME_RE = re.compile(COLLECTION_NAME_RE.pattern)

ADMIN_CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "font-src 'self' data:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)

_TEXT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}


def _not_found_plain() -> Response:
    return Response("Not Found", status_code=404, media_type="text/plain; charset=utf-8")


def _safe_join(root: Path, relative: str) -> Path | None:
    """Resolve ``relative`` below ``root``; return ``None`` for traversal attempts."""
    if "\x00" in relative or "\\" in relative:
        return None
    parts = [part for part in relative.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        return None
    root_resolved = root.resolve()
    candidate = root_resolved.joinpath(*parts).resolve() if parts else root_resolved
    try:
        candidate.relative_to(root_resolved)
    except ValueError:
        return None
    return candidate


def _guess_media_type(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in _TEXT_TYPES:
        return _TEXT_TYPES[suffix]
    guessed, _ = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"


def _file_response(path: Path, *, cache_control: str, extra_headers: dict[str, str] | None = None) -> FileResponse:
    headers = {"Cache-Control": cache_control}
    if extra_headers:
        headers.update(extra_headers)
    return FileResponse(path, media_type=_guess_media_type(path), headers=headers)


def serve_root(_: Request) -> RedirectResponse:
    return RedirectResponse("/admin/", status_code=302)


def serve_admin_redirect(_: Request) -> RedirectResponse:
    return RedirectResponse("/admin/", status_code=302)


def serve_favicon(_: Request) -> RedirectResponse:
    return RedirectResponse("/admin/favicon.svg", status_code=302)


def _serve_admin_index() -> Response:
    index = ADMIN_DIR / "index.html"
    if not index.is_file():
        return Response(
            "管理台静态资源尚未构建，请运行 scripts/build_frontend.sh。\n",
            status_code=503,
            media_type="text/plain; charset=utf-8",
        )
    return _file_response(
        index,
        cache_control="no-cache",
        extra_headers={"Content-Security-Policy": ADMIN_CSP},
    )


def serve_admin(request: Request) -> Response:
    relative = request.path_params.get("path", "") or ""
    if relative == "":
        return _serve_admin_index()
    root = ADMIN_DIR
    if not root.is_dir():
        return _serve_admin_index()
    candidate = _safe_join(root, relative)
    if candidate is None:
        return _not_found_plain()
    if candidate.is_file():
        cache = (
            "public, max-age=31536000, immutable"
            if relative.startswith("assets/")
            else "no-cache"
        )
        return _file_response(candidate, cache_control=cache)
    last_segment = relative.rstrip("/").rsplit("/", 1)[-1]
    if "." in last_segment:
        return _not_found_plain()
    # Unknown non-file routes are SPA deep links and fall back to index.html.
    return _serve_admin_index()


def serve_sdk(request: Request) -> Response:
    filename = request.path_params["filename"]
    if filename not in SDK_FILES:
        return _not_found_plain()
    target = SDK_DIR / filename
    if not target.is_file():
        return _not_found_plain()
    return _file_response(
        target,
        cache_control="no-cache",
        extra_headers={"Access-Control-Allow-Origin": "*"},
    )


def serve_apps_redirect(request: Request) -> Response:
    """Redirect legacy same-origin ``/apps/...`` URLs to the dedicated apps origin."""
    target_path = request.url.path
    if "path" not in request.path_params and not target_path.endswith("/"):
        target_path += "/"
    target = f"{resolve_apps_origin(request)}{target_path}"
    if request.url.query:
        target = f"{target}?{request.url.query}"
    return RedirectResponse(target, status_code=302)


def serve_apps_redirect_app(request: Request) -> Response:
    name = request.path_params["name"]
    target = f"/apps/{name}/"
    if request.url.query:
        target = f"{target}?{request.url.query}"
    return RedirectResponse(target, status_code=302)


def serve_apps(request: Request) -> Response:
    name = request.path_params["name"]
    if not APP_NAME_RE.match(name):
        return _not_found_plain()
    apps_root = request.app.state.ctx.config.paths.apps_dir
    app_root = _safe_join(apps_root, name)
    if app_root is None or not app_root.is_dir():
        return _not_found_plain()
    relative = request.path_params.get("path", "") or ""
    candidate = _safe_join(app_root, relative)
    if candidate is None:
        return _not_found_plain()
    if candidate.is_dir():
        candidate = candidate / "index.html"
    if not candidate.is_file():
        return _not_found_plain()
    return _file_response(candidate, cache_control="no-cache")


def static_routes(surface: str = "admin") -> list[Route]:
    if surface == "apps":
        return [
            Route("/sdk/{filename}", serve_sdk, methods=["GET"]),
            Route("/apps/{name}", serve_apps_redirect_app, methods=["GET"]),
            Route("/apps/{name}/", serve_apps, methods=["GET"]),
            Route("/apps/{name}/{path:path}", serve_apps, methods=["GET"]),
        ]
    return [
        Route("/", serve_root, methods=["GET"]),
        Route("/favicon.ico", serve_favicon, methods=["GET"]),
        Route("/admin", serve_admin_redirect, methods=["GET"]),
        Route("/admin/", serve_admin, methods=["GET"]),
        Route("/admin/{path:path}", serve_admin, methods=["GET"]),
        Route("/sdk/{filename}", serve_sdk, methods=["GET"]),
        Route("/apps/{name}", serve_apps_redirect, methods=["GET"]),
        Route("/apps/{name}/", serve_apps_redirect, methods=["GET"]),
        Route("/apps/{name}/{path:path}", serve_apps_redirect, methods=["GET"]),
    ]
