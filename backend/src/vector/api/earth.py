"""Earth twin REST routes (token required; the token holder is the owner). docs/earth-twin.md.

``GET /earth/layers`` reads the static source registry and the cache status (no network).
Every other route runs one ``earth.*`` tool through the tool service, so Guardian decides it:
the data tools need ``net.fetch`` on their layer's host (R2, read-only, audited), the models
(energy balance, Gutenberg–Richter b-value) need ``earth.model`` (R0). The answer is the
execution record and the tool output, exactly as the tool returned it (a failed or refused
call says why).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from vector.api.data import Ctx
from vector.earth import catalogue, ghcn
from vector.tools import ToolError
from vector.tools.earth import (
    ElevationArgs,
    EnergyArgs,
    Era5Args,
    GlobalTempArgs,
    GutenbergArgs,
    HindcastArgs,
    QuakeArgs,
    RegionalArgs,
    StationArgs,
    TerrainArgs,
    TrendArgs,
    WeatherArgs,
)

ACTOR = "user:owner"


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/earth", dependencies=deps)

    async def run(c: Any, tool_id: str, args: dict[str, Any]) -> dict[str, Any]:
        if not c.settings.tools_enabled:
            raise HTTPException(
                status_code=403,
                detail={"code": "tools_disabled", "message": "tools are disabled in this profile"},
            )
        try:
            rec = await c.tools.submit(tool_id, args, actor=ACTOR, origin={"api": "earth"})
        except ToolError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.to_dict()) from exc
        c.guardian.audit.append(ACTOR, f"{tool_id}.request", rec.status, {"execution_id": rec.id})
        return {
            "execution": {
                "id": rec.id,
                "status": rec.status,
                "approval_id": rec.approval_id,
                "error": rec.error or None,
            },
            "output": (rec.result or {}).get("output"),
        }

    @router.get("/layers")
    def layers(c: Ctx) -> dict[str, Any]:
        svc = c.tools.base.earth
        return {
            "layers": catalogue(),
            "stations": ghcn.stations(),
            "status": svc.status() if svc is not None else {"online": False, "configured": False},
            "kinds": {
                "observation": "measured values",
                "reanalysis": "a model constrained by observations (not a measurement)",
                "reference": "a compiled static dataset",
                "model": "computed here by a physical model",
                "scenario": "a model run under stated what-if assumptions",
            },
        }

    def dump(b: Any) -> dict[str, Any]:
        data: dict[str, Any] = b.model_dump(mode="json", exclude_none=True)
        return data

    @router.post("/terrain")
    async def terrain(c: Ctx, b: TerrainArgs) -> dict[str, Any]:
        return await run(c, "earth.terrain", dump(b))

    @router.post("/elevation")
    async def elevation(c: Ctx, b: ElevationArgs) -> dict[str, Any]:
        return await run(c, "earth.elevation", dump(b))

    @router.post("/earthquakes")
    async def earthquakes(c: Ctx, b: QuakeArgs) -> dict[str, Any]:
        return await run(c, "earth.earthquakes", dump(b))

    @router.post("/weather")
    async def weather(c: Ctx, b: WeatherArgs) -> dict[str, Any]:
        return await run(c, "earth.weather_archive", dump(b))

    @router.post("/stations")
    async def station(c: Ctx, b: StationArgs) -> dict[str, Any]:
        return await run(c, "earth.station_daily", dump(b))

    @router.post("/station-trend")
    async def station_trend(c: Ctx, b: TrendArgs) -> dict[str, Any]:
        return await run(c, "earth.station_trend", dump(b))

    @router.post("/gutenberg-richter")
    async def gutenberg(c: Ctx, b: GutenbergArgs) -> dict[str, Any]:
        return await run(c, "earth.gutenberg_richter", dump(b))

    @router.post("/energy-balance")
    async def energy(c: Ctx, b: EnergyArgs) -> dict[str, Any]:
        return await run(c, "earth.energy_balance", dump(b))

    @router.post("/global-temperature")
    async def global_temperature(c: Ctx, b: GlobalTempArgs) -> dict[str, Any]:
        return await run(c, "earth.global_temperature", dump(b))

    @router.post("/climate-hindcast")
    async def climate_hindcast(c: Ctx, b: HindcastArgs) -> dict[str, Any]:
        return await run(c, "earth.climate_hindcast", dump(b))

    @router.post("/era5-anomaly")
    async def era5_anomaly(c: Ctx, b: Era5Args) -> dict[str, Any]:
        return await run(c, "earth.reanalysis_anomaly", dump(b))

    @router.post("/regional-catalogue")
    async def regional_catalogue(c: Ctx, b: RegionalArgs) -> dict[str, Any]:
        return await run(c, "earth.regional_catalogue", dump(b))

    return router
