"""The REST API under /api: one router per area, included in the order the routes were declared
(a fixed path such as /projects/overview must come before /projects/{pid})."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api import agents, canvas, code_runs, files, gateway, memory, projects, workflows
from app.services.workspace import AppError

router = APIRouter(prefix="/api")
for _area in (projects, agents, canvas, workflows, code_runs, files, memory, gateway):
    router.include_router(_area.router)


def install_error_handlers(app) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_, exc: AppError):
        return JSONResponse({"detail": str(exc)}, status_code=exc.status)
