from pydantic_settings import BaseSettings
from pydantic import field_validator
from typing import List


class Settings(BaseSettings):
    service_name: str = "service"
    port: int = 8080
    log_level: str = "info"

    # Traffic targets: comma-separated URLs
    traffic_targets: str = ""

    # Traffic rate and pattern
    traffic_rate: float = 1.0          # requests per second (steady pattern)
    traffic_pattern: str = "steady"    # steady | burst | random

    # Burst pattern options
    burst_size: int = 10               # concurrent requests per burst
    burst_interval: float = 5.0        # seconds between bursts

    # Payload
    payload_size: int = 256            # bytes per outbound request

    @property
    def target_list(self) -> List[str]:
        return [t.strip() for t in self.traffic_targets.split(",") if t.strip()]

    class Config:
        env_file = ".env"
        extra = "ignore"


settings = Settings()

