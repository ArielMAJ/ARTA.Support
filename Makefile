-include .env
export

.PHONY: up
up: ## Start the service and its database with Docker.
	docker compose up --build --wait

.PHONY: down
down: ## Stop them.
	docker compose down

.PHONY: install
install: ## Install what the project needs.
	uv sync

.PHONY: run
run: ## Run the API without Docker.
	uv run alembic upgrade head && uv run python -m src.main

.PHONY: test-database
test-database: ## Make the database of the tests, in the Postgres of `make up`.
	docker compose exec db createdb -U postgres support_test || true
	POSTGRES_DATABASE=support_test uv run alembic upgrade head

.PHONY: check
check: ## Format, lint and test. The first time, run `make test-database` before.
	uv run ruff format --check . && uv run ruff check . && uv run pytest --cov

.PHONY: key
key: ## Make a key for a project, and the hash that goes in PROJECTS.
	@uv run python -m src.config.projects

.PHONY: revision
revision: ## Make a migration with what changed in the models: make revision MESSAGE="..."
	uv run alembic revision --autogenerate -m "$(MESSAGE)"

.PHONY: requirements
requirements: ## Write requirements.txt, which Docker and Vercel use, from uv.lock.
	uv export --no-dev --no-hashes --no-header -q -o requirements.txt

.DEFAULT_GOAL := help
help:
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' Makefile | awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-15s\033[0m %s\n", $$1, $$2}'
