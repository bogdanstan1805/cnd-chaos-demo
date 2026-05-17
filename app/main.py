import asyncio
import logging
import time
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app.config import settings
from app.models import PingRequest, PingResponse
from app import traffic

logging.basicConfig(
    level=settings.log_level.upper(),
    format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)

_start_time = time.monotonic()
_generator_task: asyncio.Task | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _generator_task
    logger.info(
        "Starting %s | pattern=%s rate=%.2f targets=%s",
        settings.service_name, settings.traffic_pattern,
        settings.traffic_rate, settings.target_list,
    )
    _generator_task = asyncio.create_task(traffic.run())
    yield
    if _generator_task:
        _generator_task.cancel()
        try:
            await _generator_task
        except asyncio.CancelledError:
            pass
    logger.info("Shutting down %s", settings.service_name)


app = FastAPI(
    title=settings.service_name,
    description="CND 2026 configurable traffic microservice",
    version="1.0.0",
    lifespan=lifespan,
)


# ── Health ────────────────────────────────────────────────────────────────────

@app.get("/health", tags=["ops"])
async def health():
    return {"status": "ok", "service": settings.service_name}


# ── Inbound traffic target ────────────────────────────────────────────────────

@app.post("/ping", response_model=PingResponse, tags=["traffic"])
async def ping(req: PingRequest):
    traffic.counters["received"] += 1
    logger.debug("← ping  source=%-20s  seq=%d  bytes=%d",
                 req.source, req.sequence, len(req.payload))
    return PingResponse(
        service=settings.service_name,
        source=req.source,
        received_bytes=len(req.payload),
        sequence=req.sequence,
        timestamp=time.time(),
    )


# ── Stats ─────────────────────────────────────────────────────────────────────

@app.get("/stats", tags=["ops"])
async def stats():
    uptime = round(time.monotonic() - _start_time, 1)
    c = traffic.counters
    per_target = {}
    for url, t in c["per_target"].items():
        avg = round(t["total_latency_ms"] / t["sent"], 2) if t["sent"] > 0 else 0.0
        per_target[url] = {**t, "avg_latency_ms": avg}

    return {
        "service": settings.service_name,
        "config": {
            "pattern": settings.traffic_pattern,
            "rate_rps": settings.traffic_rate,
            "burst_size": settings.burst_size,
            "burst_interval_s": settings.burst_interval,
            "payload_bytes": settings.payload_size,
            "targets": settings.target_list,
        },
        "uptime_seconds": uptime,
        "requests_sent": c["sent"],
        "requests_received": c["received"],
        "errors": c["errors"],
        "per_target": per_target,
    }


# ── Entrypoint ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    uvicorn.run("app.main:app", host="0.0.0.0", port=settings.port, log_level=settings.log_level)

