# Commands every task uses (AGENTS.md section 4.3). Later tasks may add to
# these targets but never change their meaning.
#
# Needs a POSIX shell, GNU make, uv and Docker: Linux, macOS, or WSL2 on
# Windows (proposal A8). The queue-volume tests use flock, which Windows lacks.
#
# The web targets are added by the frontend part of T1 (docs/SESSIONS.md
# section 4), after the backend part merges.

SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := help

BACKEND := backend
COMPOSE := docker compose -f $(BACKEND)/compose.yaml
LOAD_TEST_ENV := set -a && . tests/config/test.env && set +a
LOAD_DB_ENV := set -a && . tests/config/database.env && set +a
LOCAL_QUEUE := $(CURDIR)/.local/queue

.PHONY: help setup db-up db-down migrate test lint typecheck check-spec \
        check-contract check-prod-build run-api run-web register-status ci

help:
	@echo "setup db-up db-down migrate test lint typecheck check-spec"
	@echo "check-contract check-prod-build run-api run-web register-status ci"

## Install pinned backend dependencies (web: added by the frontend part of T1)
setup:
	cd $(BACKEND) && uv sync --locked

## Start or stop the local test database (Postgres 17 + pgvector)
db-up:
	$(COMPOSE) up -d --wait db

db-down:
	$(COMPOSE) down

## Apply migrations as the migrator role
migrate:
	cd $(BACKEND) && $(LOAD_DB_ENV) && uv run python scripts/migrate.py

## Deterministic tests; writes run records (IR-12) to run-records/out/
test:
	cd $(BACKEND) && $(LOAD_DB_ENV) && RUN_RECORDS_DIR=$(CURDIR)/run-records/out uv run pytest

## Static checks
lint:
	cd $(BACKEND) && uv run ruff check . && uv run ruff format --check .

typecheck:
	cd $(BACKEND) && uv run mypy

## The specification package checker; must exit 0
check-spec:
	python3 docs/spec/tools/validate_package.py

## api/openapi.yaml is valid OpenAPI
check-contract:
	cd $(BACKEND) && uv run openapi-spec-validator ../api/openapi.yaml

## No test hooks or test code in the production build (IR-04)
check-prod-build:
	cd $(BACKEND) && uv run python scripts/check_prod_build.py

## Run the API locally with the test configuration.
## First run on a new local volume: make run-api ARGS=--accept-queue-volume-reset
run-api:
	mkdir -p $(LOCAL_QUEUE) && chmod 700 $(LOCAL_QUEUE)
	cd $(BACKEND) && $(LOAD_TEST_ENV) && \
	  QUEUE_VOLUME_PATH=$(LOCAL_QUEUE) PORT=8000 BIND_HOST=127.0.0.1 \
	  uv run python -m app $(ARGS)

run-web:
	@echo "run-web is added by the frontend part of T1 (web/ skeleton)" >&2; exit 1

## Register status from committed run records (IR-12)
register-status:
	cd $(BACKEND) && uv run python scripts/register_status.py

## The checks CI runs, in CI's order. CI (.github/workflows/ci.yml) first runs
## `make setup`, `make db-up` and `make migrate`, then this target, then
## uploads the run records and runs `make db-down`. Locally, run setup, db-up
## and migrate once before `make ci`.
ci: check-spec lint typecheck check-contract test check-prod-build
