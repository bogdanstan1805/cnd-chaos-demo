from pydantic import BaseModel
from typing import Optional


class PingRequest(BaseModel):
    source: str
    payload: str
    sequence: int = 0


class PingResponse(BaseModel):
    service: str
    source: str
    received_bytes: int
    sequence: int
    timestamp: float


class TargetStats(BaseModel):
    url: str
    sent: int = 0
    errors: int = 0
    total_latency_ms: float = 0.0

    @property
    def avg_latency_ms(self) -> float:
        return round(self.total_latency_ms / self.sent, 2) if self.sent > 0 else 0.0


class ServiceStats(BaseModel):
    service: str
    pattern: str
    rate: float
    requests_sent: int
    requests_received: int
    errors: int
    uptime_seconds: float
    per_target: dict

