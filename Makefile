.DEFAULT_GOAL := help
PYTHON ?= python
K6 ?= k6
BASE_URL ?= http://localhost:8080

.PHONY: help up down clean logs unit integration smoke load-test docs k8s-up k8s-down

help: ## Show the available targets
	@echo "Karvan - common commands"
	@echo ""
	@echo "  make up            Build and start the Docker Compose stack"
	@echo "  make down          Stop the stack, keep local data"
	@echo "  make clean         Stop the stack and delete its volumes"
	@echo "  make logs          Follow logs for all services"
	@echo "  make unit          Run the 310 unit tests (no Docker needed)"
	@echo "  make integration   Run the integration tests against a running stack"
	@echo "  make smoke         Run the end-to-end smoke test through the gateway"
	@echo "  make load-test     Run the k6 checkout scenario"
	@echo "  make docs          Rebuild the PDFs and the load-test chart"
	@echo "  make k8s-up        Build images and deploy to the current cluster"
	@echo "  make k8s-down      Remove the Karvan namespace from the cluster"

up: ## Build and start the Docker Compose stack and wait for health
	@test -f .env || cp .env.example .env
	docker compose up -d --build --wait --wait-timeout 900

down: ## Stop the stack, keep named volumes
	docker compose down --remove-orphans

clean: ## Stop the stack and delete its named volumes
	docker compose down --remove-orphans -v

logs: ## Follow logs from every Compose service
	docker compose logs -f --tail=100

unit: ## Run unit tests (no containers required)
	$(PYTHON) -m pytest -m "not integration"

integration: ## Run integration and resilience tests against the running stack
	$(PYTHON) -m pytest tests/integration -m integration

smoke: ## Run the smoke test through the gateway or ingress
	$(PYTHON) scripts/smoke_test.py --base-url $(BASE_URL)

load-test: ## Run the k6 scenario and write summary.json
	$(K6) run loadtest/checkout.js --summary-export=loadtest/results/summary.json

docs: ## Rebuild report, design, API documentation and load chart
	$(PYTHON) scripts/build_pdf_docs.py
	$(PYTHON) scripts/build_api_docs.py
	$(PYTHON) scripts/plot_loadtest.py

k8s-up: ## Build images, deploy to Kubernetes and wait for rollouts
	bash scripts/k8s-deploy.sh

k8s-down: ## Delete the Karvan namespace and its data
	bash scripts/k8s-teardown.sh
