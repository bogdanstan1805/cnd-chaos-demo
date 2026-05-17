#!/usr/bin/env python3
"""
Experiment 2 — Pod Failure Resilience
══════════════════════════════════════
Hypothesis: When service-b's pod is forced into failure, service-a's
            error rate to service-b spikes.  Kubernetes restarts the
            container; after chaos is removed, errors drop back to ~0.

Chaos Mesh action : PodChaos  pod-failure  on service-b  (60 s)
Observer          : service-a  (sends burst traffic to service-b)
Key metrics       : error_rate, rps_sent to service-b
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from chaos_lib import run_experiment

CHAOS_YAML    = str(Path(__file__).parent / "chaos" / "02_pod_failure.yaml")
FOCUS_SERVICE = "service-a"
FOCUS_TARGET  = "http://service-b.cnd-demo.svc.cluster.local:8080"

if __name__ == "__main__":
    run_experiment(
        name          = "02_pod_failure_fix",
        title         = "Experiment 2 Fix — Pod Failure Fix: Kubernetes Self-Healing",
        chaos_yaml    = CHAOS_YAML,
        focus_service = FOCUS_SERVICE,
        focus_target  = FOCUS_TARGET,
        baseline_s    = 5,
        chaos_s       = 15,
        recovery_s    = 5,
        interval_s    = 5,
    )

