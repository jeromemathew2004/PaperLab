# ADR 0001: Use uv as the Python dependency/environment manager

**Status:** Accepted
**Date:** 2026-08-05

## Decision

Standardize on `uv` (Astral) for Python environment management, dependency resolution, and locking. `uv.lock` is committed to the repository.

## Alternatives Considered

- **Poetry** — mature, large install base, but noticeably slower dependency resolution/installs than `uv`, especially with heavy ML dependencies (torch, transformers).
- **pip + venv + requirements.txt** — the most "boring"/portable option, but no reproducible lockfile by default.

## Rationale

`uv` is a single fast binary that replaces pyenv + pip + venv + pip-tools, and its speed advantage matters directly for this project: the dependency tree includes torch and several large model-loading libraries, so install/resolve time is a real iteration-speed cost during a time-boxed build. `uv.lock` is a free byproduct of `uv add`, giving reproducibility without a separate lockfile-governance effort.

## Trade-offs

`uv` is a newer tool than Poetry with a smaller (though rapidly growing) install base. `PRD.md` §16 lists "dependency lockfile" under deferred/post-MVP work — that line refers to lockfile *governance process* (renewal policy, drift audits), not the lockfile artifact itself, which costs nothing extra to commit under `uv`.

## Amendment (2026-08-05): `requirements.txt` is a generated export, not a second source of truth

`requirements.txt` (runtime) and `requirements-dev.txt` (runtime + dev extra) are committed so the project can be installed with plain `pip` by anyone who does not want to adopt `uv` — and, later, so the Day-27 Docker image can install dependencies without putting `uv` in the image.

**Both are generated from `uv.lock` and must never be hand-edited.** `pyproject.toml` declares dependencies and `uv.lock` resolves them; these two files are a rendering of that resolution, fully pinned and including transitive dependencies and environment markers. Each carries the exact command that produced it in a header comment. Regenerate both after any dependency change:

```bash
uv export --frozen --no-dev --no-hashes --no-emit-project --no-annotate -o requirements.txt
uv export --frozen --no-dev --extra dev --no-hashes --no-emit-project --no-annotate -o requirements-dev.txt
```

Hashes are omitted deliberately: `uv.lock` is the reproducibility guarantee for this project, and a hash-pinned export is both unreadable and prone to failing on platforms whose wheels were not resolved. `--no-emit-project` keeps the project itself out of the list, so `pip install -r` needs no build backend.
