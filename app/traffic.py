"""
Async background traffic generator.
Reads config once at import time; started/stopped via asyncio tasks in main.py lifespan.
"""
import asyncio
import logging
import os
import random
import time

import httpx

from app.config import settings
from app.models import PingRequest

logger = logging.getLogger(__name__)

# Shared in-memory counters (written here, read by /stats endpoint)
counters: dict = {
    "sent": 0,
    "received": 0,
    "errors": 0,
    "per_target": {},   # url -> {sent, errors, total_latency_ms}
}

_sequence = 0


def _next_seq() -> int:
    global _sequence
    _sequence += 1
    return _sequence


def _payload() -> str:
    """Generate a random hex payload of the configured size."""
    return os.urandom(settings.payload_size).hex()


async def _send_one(client: httpx.AsyncClient, target: str) -> None:
    seq = _next_seq()
    body = PingRequest(source=settings.service_name, payload=_payload(), sequence=seq)
    t0 = time.monotonic()
    try:
        resp = await client.post(f"{target}/ping", json=body.model_dump(), timeout=5.0)
        latency_ms = (time.monotonic() - t0) * 1000
        resp.raise_for_status()
        counters["sent"] += 1
        t = counters["per_target"].setdefault(target, {"sent": 0, "errors": 0, "total_latency_ms": 0.0})
        t["sent"] += 1
        t["total_latency_ms"] += latency_ms
        # logger.info("→ %-40s  seq=%-5d  %d  %.1fms", target, seq, resp.status_code, latency_ms)
    except Exception as exc:
        counters["errors"] += 1
        t = counters["per_target"].setdefault(target, {"sent": 0, "errors": 0, "total_latency_ms": 0.0})
        t["errors"] += 1
        logger.warning("✗ %-40s  seq=%-5d  %s", target, seq, exc)


async def _steady(client: httpx.AsyncClient) -> None:
    """Round-robin, one request every 1/rate seconds."""
    targets = settings.target_list
    idx = 0
    interval = 1.0 / max(settings.traffic_rate, 0.01)
    while True:
        await _send_one(client, targets[idx % len(targets)])
        idx += 1
        await asyncio.sleep(interval)


async def _burst(client: httpx.AsyncClient) -> None:
    """Fire BURST_SIZE requests concurrently, pause BURST_INTERVAL seconds."""
    targets = settings.target_list
    while True:
        tasks = [_send_one(client, random.choice(targets)) for _ in range(settings.burst_size)]
        await asyncio.gather(*tasks)
        logger.info("burst of %d sent, sleeping %.1fs", settings.burst_size, settings.burst_interval)
        await asyncio.sleep(settings.burst_interval)


async def _random_pattern(client: httpx.AsyncClient) -> None:
    """Random target, random count (1..burst_size), random delay."""
    targets = settings.target_list
    while True:
        count = random.randint(1, max(settings.burst_size, 1))
        tasks = [_send_one(client, random.choice(targets)) for _ in range(count)]
        await asyncio.gather(*tasks)
        max_interval = 2.0 / max(settings.traffic_rate, 0.01)
        await asyncio.sleep(random.uniform(0.1, max(max_interval, 0.2)))


async def run() -> None:
    """Entry point — select pattern and loop forever."""
    targets = settings.target_list
    if not targets:
        logger.info("[%s] No TRAFFIC_TARGETS set — generator idle.", settings.service_name)
        return

    logger.info(
        "[%s] Traffic generator starting: pattern=%s rate=%.2f targets=%s",
        settings.service_name, settings.traffic_pattern, settings.traffic_rate, targets,
    )

    async with httpx.AsyncClient() as client:
        pattern = settings.traffic_pattern.lower()
        if pattern == "burst":
            await _burst(client)
        elif pattern == "random":
            await _random_pattern(client)
        else:
            await _steady(client)

