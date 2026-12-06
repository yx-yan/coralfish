"""Agent Gateway: subscription CLI status, probes and the extra-usage consent."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from app.api.deps import (
    Ctx,
    GatewayId,
)

router = APIRouter()


# ---- Agent Gateway (subscription CLIs) ---------------------------------------------------------
@router.get("/gateway")
async def gateway_status(ctx: Ctx, refresh: bool = False) -> dict[str, Any]:
    return {
        "deployment": ctx.gateway.deployment,
        "adapters": await ctx.gateway.status(force=refresh),
        "sessions": ctx.gateway.session_view(),
    }


@router.post("/gateway/{adapter_id}/probe")
async def gateway_probe(adapter_id: GatewayId, ctx: Ctx) -> dict[str, Any]:
    """Runs ONE real minimal call through the vendor CLI (uses a little of the plan). Human-initiated."""
    result = await ctx.gateway.probe(adapter_id)
    return {"result": result, "adapters": await ctx.gateway.status()}


class ExtraUsageBody(BaseModel):
    acknowledged: bool


@router.post("/gateway/{adapter_id}/extra-usage")
async def gateway_extra_usage(adapter_id: GatewayId, body: ExtraUsageBody, ctx: Ctx) -> dict[str, Any]:
    ctx.gateway.acknowledge_extra_usage(adapter_id, body.acknowledged)
    return {"adapters": await ctx.gateway.status()}
