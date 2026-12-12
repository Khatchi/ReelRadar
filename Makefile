.DEFAULT_GOAL := help

PYTHON ?= .venv/bin/python
PIP ?= .venv/bin/pip
RUFF ?= .venv/bin/ruff
PIP_AUDIT ?= .venv/bin/pip-audit
COMPOSE ?= docker compose

.PHONY: help venv install env migrate makemigrations superuser run shell test \
	check lint audit schema migrations-check ci \
	up down down-v logs ps docker-test docker-shell docker-migrate

help: ## Show available targets
	@awk 'BEGIN {FS = ":.*##"; printf "Usage:\n  make <target>\n\nTargets:\n"} /^[a-zA-Z0-9_-]+:.*##/ { printf "  %-18s %s\n", $$1, $$2 }' $(MAKEFILE_LIST)

venv: ## Create local Python 3.12 virtual environment
	python3 -m venv .venv

install: ## Install runtime and dev dependencies into .venv
	$(PIP) install -r requirements-dev.txt

env: ## Copy .env.example to .env if .env does not exist
	@if [ -f .env ]; then \
		echo ".env already exists; not overwriting."; \
	else \
		cp .env.example .env && echo "Created .env from .env.example"; \
	fi

migrate: ## Apply database migrations
	$(PYTHON) manage.py migrate

makemigrations: ## Generate new database migrations
	$(PYTHON) manage.py makemigrations

superuser: ## Create a Django superuser
	$(PYTHON) manage.py createsuperuser

run: ## Start the Django development server
	$(PYTHON) manage.py runserver

shell: ## Open the Django shell
	$(PYTHON) manage.py shell

test: ## Run the full Django test suite
	$(PYTHON) manage.py test -v 2

check: ## Run Django system checks
	$(PYTHON) manage.py check

lint: ## Run ruff linter
	$(RUFF) check .

audit: ## Run pip-audit on runtime requirements
	$(PIP_AUDIT) -r requirements.txt

schema: ## Validate the OpenAPI 3 schema strictly
	$(PYTHON) manage.py spectacular --validate --fail-on-warn > /dev/null

migrations-check: ## Verify no uncreated model migrations exist
	$(PYTHON) manage.py makemigrations --check --dry-run

ci: lint check migrations-check schema audit test ## Run all CI checks locally

up: ## Build and start Docker services in the background
	$(COMPOSE) up -d --build

down: ## Stop Docker services (keeps database volume)
	$(COMPOSE) down

down-v: ## DESTRUCTIVE: Stop Docker services and delete database volumes
	@echo "WARNING: This will stop containers and permanently DELETE Docker database volumes."
	@printf "Are you sure? [y/N] "; \
	read ans; \
	if [ "$$ans" = "y" ] || [ "$$ans" = "Y" ]; then \
		$(COMPOSE) down -v; \
	else \
		echo "Aborted."; \
	fi

logs: ## Tail Docker service logs
	$(COMPOSE) logs -f

ps: ## Show Docker service status
	$(COMPOSE) ps

docker-test: ## Run tests inside the web container
	$(COMPOSE) exec -T web python manage.py test -v 2

docker-shell: ## Open a Django shell inside the web container
	$(COMPOSE) exec web python manage.py shell

docker-migrate: ## Run database migrations inside the web container
	$(COMPOSE) exec -T web python manage.py migrate
