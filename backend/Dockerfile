# syntax=docker/dockerfile:1.7
FROM python:3.13-slim-bookworm AS builder

ENV PYTHONDONTWRITEBYTECODE=1     PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build

COPY requirements.lock ./
RUN --mount=type=cache,target=/root/.cache/pip     pip wheel --wheel-dir /wheels -r requirements.lock


FROM python:3.13-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1     PYTHONUNBUFFERED=1     PYTHONPATH=/app

WORKDIR /app

RUN apt-get update &&     apt-get upgrade -y --no-install-recommends &&     rm -rf /var/lib/apt/lists/* &&     groupadd --system --gid 10001 appuser &&     useradd --system --uid 10001 --gid appuser --create-home appuser

COPY --from=builder /wheels /wheels
RUN pip install --no-cache-dir --no-index --find-links=/wheels /wheels/*.whl &&     rm -rf /wheels       /usr/local/lib/python3.13/site-packages/pip*       /usr/local/lib/python3.13/site-packages/setuptools*       /usr/local/lib/python3.13/site-packages/wheel*       /usr/local/lib/python3.13/ensurepip

COPY --chown=10001:10001 app ./app
COPY --chown=10001:10001 alembic ./alembic
COPY --chown=10001:10001 alembic.ini ./
COPY --chown=10001:10001 models ./models
COPY --chown=10001:10001 scripts ./scripts

USER 10001:10001

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=3     CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips=127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"]
