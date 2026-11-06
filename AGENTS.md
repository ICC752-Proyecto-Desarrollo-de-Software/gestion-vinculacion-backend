# AGENTS.md

## Project

FastAPI + async SQLAlchemy (asyncpg/PostgreSQL) + Alembic backend for "Gestión de Vinculación Temprana" (UFRO). Auth is federated through Firebase Admin SDK. Python >=3.14, managed with `uv`. Identifiers (files, folders, functions, variables, endpoints, test names) are in English; comments/docstrings and commit messages are in Spanish. The README (Spanish) has the full setup walkthrough.

## Commands

```bash
docker compose up --build                 # db + migrate (alembic upgrade head) + api on :8000 (/docs, /health)
uv run uvicorn app.main:app --reload      # API outside Docker (needs .env and a reachable Postgres)
uv run pytest                             # all tests
uv run pytest tests/test_activities.py::test_name -x   # single test
uv run --only-group dev ruff check .      # lint (CI)
uv run --only-group dev ruff format .     # format; CI runs `ruff format --check .`
uv run alembic revision --autogenerate -m "descripcion"
uv run alembic upgrade head
docker compose run --rm api python scripts/seed_roles.py   # also seed_coordinator.py [email], seed_faculties_degrees.py
```

CI (`.github/workflows/ci.yml`): lint → test → build/push image to GHCR (push to `main`/`develop`) → on `develop`, `repository_dispatch` to the separate deployment repo. Ruff must pass both `check` and `format --check`.

## Architecture

Layered, domain-modular. Dependencies flow one way: `routers → services → repositories → models`. Routers never touch the DB; repositories hold only queries, no business rules.

- `app/auth/` — cross-cutting auth module (guards, routers, services, repositories, schemas, models for user/role/coordinator). **It must not depend on `app/modules/*`** (no imports or relationships into business modules).
- `app/modules/<name>/` — business modules (`activities`, `application_call`, `student_staff`), each with `models/ repositories/ routers/ schemas/ services/`. The package `__init__.py` re-exports its router(s).
- `app/shared/` — code shared across modules (`pagination.py`, `calendar/` Google Calendar integration incl. webhook, sync service and a watch-renewal scheduler started in the FastAPI lifespan).
- `app/core/` — `config.py` (pydantic-settings from `.env`) and `database/` (async engine, `get_db`, declarative `Base`).

### Wiring a new module (registration is manual, order matters)

1. **Models**: add the module's `models` *package* import to `app/models.py` (never individual `*_model.py` files): `app.auth.models` first, then `app.modules.<x>.models` alphabetically, with `# noqa: F401`. This is what Alembic's `target_metadata` and string-based `relationship`s depend on; always import `Base` from `app.models`, not `app.core.database.base`.
2. **Router**: import it in `app/api/router.py` as `<name>_router` and `include_router` (auth first, then alphabetical). Everything is mounted under `/api`; each router defines its own domain prefix.

### Auth model

Guards in `app/auth/guards/auth_guard.py` (`auth_guard`, `coordinator_guard`, `student_staff_guard`) verify the Firebase token and resolve the local user. `users.id_user` is an autoincrement INT; Firebase is linked **only via the unique email** (the Firebase UID is not stored). Roles (`coordinador`, `laborante`, `administrador`) are decided by email domain (`COORDINATOR_VALID_EMAIL`, `STUDENT_STAFF_VALID_EMAIL`) and seeded in the `roles` table. Coordinators must be pre-registered in the DB (else 403); laborantes are auto-created in `users` on first login.

File suffixes are fixed per layer: `_router.py`, `_service.py`, `_schema.py`, `_repository.py`, `_model.py`, `_guard.py`. Cross-module logic goes through the **service** layer (a service may call another module's service); never import another module's repositories or models. `core/` is framework/infra only (no business rules); `shared/` is reusable domain code with no single owner. Extend an existing module unless the code is a new entity with its own tables and lifecycle.

### Migrations

Alembic lives in `migrations/` (not `alembic/`); filenames are timestamped (`YYYY_MM_DD_HHMM-<rev>_<slug>`). Migrations are applied by the `migrate` compose service before the API starts.

### Tests

`tests/` uses pytest with `pythonpath = ["."]`. `scripts/test_calendar_live.py` is a manual live-API check, not part of the suite.

### Conventions

Per the docs repo (`../gestion-vinculacion-docs`, `CONTRIBUTING.md` and `backend/`):

- GitFlow: branch from `develop` as `<type>/<short-description>` (`feature`, `bugfix`, `refactor`, `docs`, `test`, `release`; `hotfix` from `main`). Never commit directly to `main`/`develop`; open a PR into `develop`, approved by someone other than the author, with lint, format and tests passing.
- Conventional Commits in Spanish: `<tipo>[alcance]: <descripción>` with types `feat|fix|docs|style|refactor|test|chore`; no generic messages.
- Schema/data-model changes are specified in the project's Google Doc / docs repo first; module and auth docs live in `backend/modules/` and `backend/auth/` there. The docs repo is the only one committed straight to `main`.
