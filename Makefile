IMAGE   ?= cnd-demo
TAG     ?= local
NS      = cnd-demo
R       = 2
SVC     = service-b

.PHONY: build up down deploy undeploy stats logs-a logs-b logs-c reload-a reload-b reload-c scale scale-down help

## ── Docker / Compose ─────────────────────────────────────────────────────────

build:          ## Build the Docker image
	docker build -t $(IMAGE):$(TAG) .

up: build       ## Build & start all services with Docker Compose
	docker compose up -d
	@echo ""
	@echo "  service-a → http://localhost:8081/stats"
	@echo "  service-b → http://localhost:8082/stats"
	@echo "  service-c → http://localhost:8083/stats"

down:           ## Stop and remove Docker Compose services
	docker compose down

## ── Kubernetes ───────────────────────────────────────────────────────────────

kind-load:      ## Load image into a local kind cluster
	kind load docker-image $(IMAGE):$(TAG)

deploy:         ## Apply all Kubernetes manifests
	kubectl apply -f k8s/
	@echo ""
	@echo "Waiting for pods..."
	kubectl rollout status deployment/service-a -n $(NS)
	kubectl rollout status deployment/service-b -n $(NS)
	kubectl rollout status deployment/service-c -n $(NS)

undeploy:       ## Delete the cnd-demo namespace (removes everything)
	kubectl delete namespace $(NS) --ignore-not-found

## ── Live demo helpers ────────────────────────────────────────────────────────

stats:          ## Fetch /stats from all three services (kubectl exec)
	@echo "\n=== service-a ==="; \
	kubectl exec -n $(NS) deployment/service-a -- \
	  python -c "import urllib.request,json; print(json.dumps(json.load(urllib.request.urlopen('http://localhost:8080/stats')), indent=2))"
	@echo "\n=== service-b ==="; \
	kubectl exec -n $(NS) deployment/service-b -- \
	  python -c "import urllib.request,json; print(json.dumps(json.load(urllib.request.urlopen('http://localhost:8080/stats')), indent=2))"
	@echo "\n=== service-c ==="; \
	kubectl exec -n $(NS) deployment/service-c -- \
	  python -c "import urllib.request,json; print(json.dumps(json.load(urllib.request.urlopen('http://localhost:8080/stats')), indent=2))"

scale:          ## Scale a deployment. e.g. make scale SVC=service-b REPLICAS=2
	kubectl scale deployment/$(SVC) --replicas=$(R) -n $(NS)

scale-down:     ## Scale all deployments back to 1 replica
	kubectl scale deployment/${SVC} --replicas=1 -n $(NS)

logs-a:         ## Tail logs for service-a
	kubectl logs -n $(NS) -l app=service-a -f --tail=30

logs-b:         ## Tail logs for service-b
	kubectl logs -n $(NS) -l app=service-b -f --tail=30

logs-c:         ## Tail logs for service-c
	kubectl logs -n $(NS) -l app=service-c -f --tail=30

# Live-patch a ConfigMap value without rebuilding (demo: change burst size)
# Usage: make patch-rate SVC=service-a RATE=5
patch-rate:     ## Patch TRAFFIC_RATE for a service.  e.g. make patch-rate SVC=service-a RATE=5
	kubectl patch configmap $(SVC)-config -n $(NS) \
	  --type merge -p '{"data":{"TRAFFIC_RATE":"$(RATE)"}}'
	kubectl rollout restart deployment/$(SVC) -n $(NS)

# Usage: make patch-pattern SVC=service-b PATTERN=burst
patch-pattern:  ## Patch TRAFFIC_PATTERN for a service
	kubectl patch configmap $(SVC)-config -n $(NS) \
	  --type merge -p '{"data":{"TRAFFIC_PATTERN":"$(PATTERN)"}}'
	kubectl rollout restart deployment/$(SVC) -n $(NS)

help:           ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*##' $(MAKEFILE_LIST) | \
	  awk 'BEGIN {FS = ":.*## "}; {printf "  \033[36m%-20s\033[0m %s\n", $$1, $$2}'

