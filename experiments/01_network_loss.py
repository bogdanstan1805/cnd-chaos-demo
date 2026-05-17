#!/usr/bin/env python3
"""
Experiment 1 — Network Loss
════════════════════════════
Hypothesis: When 100 % packet loss is injected on service-c,
            service-b's error rate rises and latency increases
            significantly, demonstrating how network
            failure degrades inter-service communication.

Chaos Mesh action : NetworkChaos  loss (100 %)  on service-c
Observer          : service-b  (steady 2 rps to service-c)
Key metrics       : error_rate, rps_sent, latency to service-c
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from chaos_lib import run_experiment

CHAOS_YAML    = str(Path(__file__).parent / "chaos" / "01_network_loss.yaml")
FOCUS_SERVICE = "service-b"
FOCUS_TARGET  = "http://service-c.cnd-demo.svc.cluster.local:8080"

if __name__ == "__main__":
    run_experiment(
        name          = "01_network_loss",
        title         = "Experiment 1 — Network loss: Network Loss between service-b and service-c",
        chaos_yaml    = CHAOS_YAML,
        focus_service = FOCUS_SERVICE,
        focus_target  = FOCUS_TARGET,
        baseline_s    = 20,
        chaos_s       = 30,
        recovery_s    = 20,
        interval_s    = 5,
    )

