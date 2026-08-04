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
