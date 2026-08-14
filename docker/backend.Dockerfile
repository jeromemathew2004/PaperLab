# Backend image, shared by three services in docker-compose.yml (api, worker,
# migrate) via one `command:` override apiece -- one dependency set to build
# and keep in sync, not three.
#
# Built with `uv` (docs/adr/0001-use-uv.md) against the committed `uv.lock`,
# so the image resolves the exact versions CI and local dev already verified
# rather than a second, driftable `pip install` path.

FROM python:3.11-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/

WORKDIR /app

# libgomp1: the OpenMP runtime torch's CPU wheels need at import time, not
# just at build time -- omitting it fails on first `import torch`, not on
# `docker build`.
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# Dependencies first and installed from the lockfile alone, so this layer
# only invalidates on a real dependency change -- not on every source edit.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-install-project --no-dev

# Everything the app actually imports at runtime. Deliberately not `COPY . .`:
# frontend/, tests/, docs/, datasets/ are irrelevant to this image and would
# just widen the layer that invalidates on every source change.
COPY core ./core
COPY api ./api
COPY cli ./cli
COPY alembic ./alembic
COPY alembic.ini ./
COPY prompts ./prompts
COPY configs ./configs
RUN uv sync --locked --no-dev

ENV PATH="/app/.venv/bin:${PATH}"
# Unbuffered so `docker compose logs` shows output as it happens rather than
# after Python's stdout buffer fills.
ENV PYTHONUNBUFFERED=1

EXPOSE 8000

# The API server is the default; docker-compose.yml overrides `command:` for
# the worker and the one-shot migration step.
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
