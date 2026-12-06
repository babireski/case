# Developer commands. Run `make` or `make help` to list them.
# Recipes use POSIX sh only (the default /bin/sh), no bash-specific syntax.
# Commands are hidden by default; add VERBOSE=1 to show them (e.g. `make test VERBOSE=1`).

.DEFAULT_GOAL := help
.PHONY: help up down restart logs status simulate test coverage clean reset

# Hide the commands Make would echo, unless VERBOSE=1 is given.
VERBOSE ?=
ifneq ($(VERBOSE),1)
.SILENT:
endif

# Optional: limit `make logs` to one compose service, e.g. `make logs SERVICE=mongo`.
SERVICE ?=

# Optional: limit `make test` and `make coverage` to some paths, e.g. `make test TESTS=shared`.
# Empty runs everything in testpaths (see pyproject.toml).
TESTS ?=

# Set FORCE=1 to skip the confirmation question in `make reset`.
FORCE ?=

# Optional: MongoDB for the tests marked `mongo` (they skip without it). Run `make up`
# first, then e.g. `make test MONGO_TEST_URI=mongodb://localhost:27017`. In the local
# container mode the host network is used so that localhost reaches the published port.
# REQUIRE_MONGO=1 makes those tests fail instead of skip (CI sets it).
MONGO_TEST_URI ?=
REQUIRE_MONGO ?=
export MONGO_TEST_URI
export REQUIRE_MONGO

PYTHON_IMAGE ?= python:3.12-slim
PIP_CACHE_VOLUME ?= pip-cache

# Test runner.
# Locally, pytest runs inside a throwaway container as the current user, so no
# root-owned files appear in the working tree. When CI=true (GitHub Actions sets
# it automatically) pytest runs directly with the current interpreter, which
# avoids Docker-in-Docker; the workflow installs the dependencies beforehand.
# Run `make test CI=true` to force the direct mode locally.
ifeq ($(CI),true)
define run_pytest
python -m pytest $(1)
endef
prepare_runner :=
else
define run_pytest
docker run --rm \
	--user "$$(id -u):$$(id -g)" \
	-e HOME=/tmp \
	-e PYTHONDONTWRITEBYTECODE=1 \
	-e HYPOTHESIS_STORAGE_DIRECTORY=/tmp/hypothesis \
	-e PIP_CACHE_DIR=/pip-cache \
	-e PIP_DISABLE_PIP_VERSION_CHECK=1 \
	$(if $(MONGO_TEST_URI),--network host -e MONGO_TEST_URI -e REQUIRE_MONGO) \
	-v "$(CURDIR):/app" \
	-v $(PIP_CACHE_VOLUME):/pip-cache \
	-w /app \
	$(PYTHON_IMAGE) \
	sh -c 'pip install --user -q --no-warn-script-location -r requirements-dev.txt && python -m pytest $(1)'
endef
# A new named volume is owned by root; make it writable for any user.
prepare_runner = docker run --rm -v $(PIP_CACHE_VOLUME):/pip-cache $(PYTHON_IMAGE) chmod 777 /pip-cache
endif

help: ## Show this help
	awk 'BEGIN {FS = ":.*## "} /^[a-z]+:.*## / {printf "  %-10s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

up: ## Rebuild the images and start the services in the background
	docker compose up -d --build

down: ## Stop the services (keeps the database data)
	docker compose down

restart: ## Stop, rebuild and start the services again (keeps the database data)
	docker compose down
	docker compose up -d --build

logs: ## Follow the service logs (optional: SERVICE=mongo)
	docker compose logs -f $(SERVICE)

status: ## Show the state of the services
	docker compose ps

simulate: ## Start the Simulator with a scenario (e.g. SCENARIO=overheat)
	SCENARIO="$(SCENARIO)" docker compose up -d --build --force-recreate simulator

test: ## Run the test suite (optional: TESTS=shared)
	$(prepare_runner)
	$(call run_pytest,-q -p no:cacheprovider $(TESTS))

coverage: ## Run the tests with a coverage report (HTML in htmlcov/)
	$(prepare_runner)
	$(call run_pytest,-q -p no:cacheprovider --cov --cov-report=term-missing --cov-report=html $(TESTS))

clean: ## Remove caches and coverage output (keeps Docker volumes)
	rm -rf .pytest_cache .hypothesis .coverage htmlcov
	find . -name __pycache__ -type d -not -path './.git/*' -prune -exec rm -rf {} +

reset: ## Erase all database data (asks first; FORCE=1 skips the question)
	if [ -z "$(FORCE)" ]; then \
		printf 'Erase all database data? [y/N] '; \
		read answer; \
		case "$$answer" in \
			y|Y) ;; \
			*) echo 'Cancelled. Nothing was erased.'; exit 0 ;; \
		esac; \
	fi; \
	docker compose down -v
