#!/usr/bin/env python3
"""
Experiment 2 — CPU Stress (Noisy Neighbour)
════════════════════════════════════════════
Hypothesis: Saturating service-c's CPU forces it to queue requests
            longer before responding.  service-a and service-b observe
            rising latency to service-c, proving resource contention
            degrades SLOs even when the service stays "up".

Chaos Mesh action : StressChaos  4 workers × 90 % CPU  on service-c  (60 s)
Observer          : service-a  (sends burst traffic to service-c)
Key metrics       : avg_latency_ms to service-c, throughput
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from chaos_lib import run_experiment

CHAOS_YAML    = str(Path(__file__).parent / "chaos" / "03_cpu_stress.yaml")
FOCUS_SERVICE = "service-a"
FOCUS_TARGET  = "http://service-c.cnd-demo.svc.cluster.local:8080"

if __name__ == "__main__":
    run_experiment(
        name          = "03_cpu_stress",
        title         = "Experiment 3 — CPU Stress: Noisy Neighbour on service-c",
        chaos_yaml    = CHAOS_YAML,
        focus_service = FOCUS_SERVICE,
        focus_target  = FOCUS_TARGET,
        baseline_s    = 20,
        chaos_s       = 40,
        recovery_s    = 20,
        interval_s    = 5,
        exclude_during_chaos=["service-c"]
    )

