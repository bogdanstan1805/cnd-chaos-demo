# CND 2026 — Configurable Traffic Demo

Three identical microservices deployed on Kubernetes (or Docker Compose), each generating configurable inter-service HTTP traffic to illustrate cloud-native patterns live on stage.

```
        ┌─────────────┐
        │  service-a  │  ← random from C
        │  (burst →)  │
        └──────┬──────┘
               │ burst (8 req / 4 s)
       ┌───────┴────────┐
       ▼                ▼
┌─────────────┐  ┌─────────────┐
│  service-b  │  │  service-c  │
│ (steady 2/s)│  │  (random ←) │
└──────┬──────┘  └──────▲──────┘
       │  steady 2 rps  │
       └────────────────┘
```

---

## Prerequisites

| Tool | Version |
|---|---|
| Docker | 24 + |
| Docker Compose | v2 |
| kubectl | 1.29 + |
| Kubernetes cluster | Docker Desktop K8s **or** `kind` |

---

## Quick Start — Docker Compose (local, no K8s needed)

```bash
make up
# service-a → http://localhost:8081/stats
# service-b → http://localhost:8082/stats
# service-c → http://localhost:8083/stats

make down
```

---

## Kubernetes Deploy

```bash
# 1. Build the image
make build

# 2a. Docker Desktop K8s — image is already available, just deploy:
make deploy

# 2b. kind cluster — load image first, then deploy:
make kind-load
make deploy

# Watch pods come up
kubectl get pods -n cnd-demo -w

# Tail live logs
make logs-a     # or logs-b, logs-c

# Fetch stats JSON from all three pods
make stats

# Tear everything down
make undeploy
```

---

## Configuration Reference

All behaviour is controlled by environment variables (set in ConfigMaps for K8s, `environment:` blocks in Compose).

| Variable | Default | Description |
|---|---|---|
| `SERVICE_NAME` | `service` | Label shown in every log line and response |
| `PORT` | `8080` | HTTP listen port |
| `TRAFFIC_TARGETS` | _(empty)_ | Comma-separated target URLs. Empty = generator idle |
| `TRAFFIC_PATTERN` | `steady` | `steady` / `burst` / `random` |
| `TRAFFIC_RATE` | `1.0` | Requests per second (used by `steady` and `random`) |
| `BURST_SIZE` | `10` | Concurrent requests per burst (used by `burst` and `random`) |
| `BURST_INTERVAL` | `5.0` | Seconds between bursts |
| `PAYLOAD_SIZE` | `256` | Bytes of random data in every outbound request |
| `LOG_LEVEL` | `info` | `debug` / `info` / `warning` |

---

## API Endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Liveness / readiness probe |
| `POST` | `/ping` | Inbound traffic target — accepts `PingRequest` JSON |
| `GET` | `/stats` | Live counters: sent, received, errors, latency per target |
| `GET` | `/docs` | Auto-generated Swagger UI |

---

## Live Demo Talking Points

1. **Single image, three behaviours** — `kubectl describe configmap service-a-config -n cnd-demo` shows the only difference between pods is config data.

2. **Change traffic in real time** without rebuilding:
   ```bash
   # Double the burst size on service-a
   make patch-rate SVC=service-a RATE=5

   # Switch service-b to burst mode
   make patch-pattern SVC=service-b PATTERN=burst
   ```

3. **Scale a service** and watch traffic distribute:
   ```bash
   kubectl scale deployment service-b --replicas=3 -n cnd-demo
   make stats
   ```

4. **Kill a pod** and observe self-healing:
   ```bash
   kubectl delete pod -n cnd-demo -l app=service-b
   kubectl get pods -n cnd-demo -w
   ```

5. **Observe the triangle** — `make logs-a` shows outbound arrows (`→`) and inbound arrows (`←`) interleaved, proving all three links are active.

