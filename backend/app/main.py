"""FastAPI application factory."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse

from app.api.routes import install_error_handlers, router
from app.config import Settings
from app.gateway import AgentGateway
from app.logging_setup import install_redaction
from app.providers.base import ModelProvider
from app.services.context import AppContext


def create_app(
    settings: Settings | None = None,
    provider_overrides: dict[str, ModelProvider] | None = None,
    gateway: AgentGateway | None = None,
):
    settings = settings or Settings()
    install_redaction(settings.secret_values())
    ctx = AppContext(settings, provider_overrides, gateway)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await ctx.startup()
        yield
        await ctx.shutdown()

    app = FastAPI(title="Coralfish", version="0.1.0", lifespan=lifespan)
    app.state.ctx = ctx
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_host_list())
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list(),
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Content-Type"],
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    @app.middleware("http")
    async def own_pages_only(request: Request, call_next):
        """CORS stops another site reading an answer, not sending a request without a body (a CLI
        probe, which uses quota). A browser names the page's origin on every write: check it."""
        origin = request.headers.get("origin")
        ours = (
            not origin
            or origin in settings.cors_origin_list()
            or urlsplit(origin).netloc == request.headers.get("host")
        )
        if not ours and request.method not in ("GET", "HEAD", "OPTIONS"):
            return JSONResponse({"detail": "Requests from other sites are not accepted."}, 403)
        return await call_next(request)

    install_error_handlers(app)
    app.include_router(router)
    _mount_frontend(app, settings.frontend_dist)
    return app


def _mount_frontend(app: FastAPI, dist: Path) -> None:
    """Serve the built SPA when it exists (Docker / production); the Vite dev server is used otherwise."""
    index = dist / "index.html"
    root = dist.resolve()

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str):
        if path.startswith("api/"):
            return JSONResponse({"detail": "Not found."}, status_code=404)
        if not index.exists():
            return JSONResponse(
                {"detail": "Frontend not built. Run the Vite dev server or `npm run build` in frontend/."},
                status_code=404,
            )
        candidate = (dist / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(root):
            return FileResponse(candidate)
        return FileResponse(index)


logging.getLogger("coralfish").setLevel(logging.INFO)
