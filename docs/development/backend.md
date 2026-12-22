# Backend & API Development

The backend uses **FastAPI**, **SQLAlchemy**, **Alembic**, and **Python 3.13**.

## API Documentation
When running locally or in Docker, interactive OpenAPI docs are available at `/docs` and the schema at `/openapi.json` (verified by `backend/tests/test_p1_openapi_contract.py`).

## Quality Checks
- Lint: `ruff check app`
- Typecheck: `mypy app --config-file pyproject.toml`
- Migrations: `alembic upgrade head`
- Audit: `pip-audit -r requirements.lock`
- Tests & coverage (>=90%): `pytest -v --cov=app --cov-fail-under=90`
