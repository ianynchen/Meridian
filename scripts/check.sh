#!/usr/bin/env bash
set -euo pipefail

# Meridian's quality gate: one section per package, across both toolchains
# (ARCHITECTURE §6).
#
#   check.sh            every package -- what the pre-push hook runs
#   check.sh python     the Python packages only
#   check.sh web        the TypeScript packages only
#
# The split exists so CI's two jobs each run one toolchain and a failure names
# which one, rather than one job reporting "check failed".

usage() {
  echo "usage: $(basename "$0") [python|web]" >&2
  exit 64
}

TARGET="${1:-all}"
case "$TARGET" in
  all | python | web) ;;
  *) usage ;;
esac

run_python() {
  echo "== meridian-core =="
  uv run ruff format --check packages/meridian-core/src packages/meridian-core/tests
  uv run ruff check packages/meridian-core/src packages/meridian-core/tests
  # `mypy src` is the strict-mode contract; tests are not otherwise type-checked.
  uv run mypy --config-file packages/meridian-core/pyproject.toml packages/meridian-core/src
  # ARCHITECTURE §3's import-linter contracts are declared in this package's
  # pyproject.toml and cover the whole `meridian` namespace, so they run once
  # here rather than per member.
  uv run lint-imports --config packages/meridian-core/pyproject.toml
  uv run pytest -c packages/meridian-core/pyproject.toml packages/meridian-core/tests -q

  echo "== meridian-api =="
  uv run ruff format --check apps/meridian-api/src apps/meridian-api/tests
  uv run ruff check apps/meridian-api/src apps/meridian-api/tests
  uv run mypy --config-file apps/meridian-api/pyproject.toml apps/meridian-api/src
  uv run pytest -c apps/meridian-api/pyproject.toml apps/meridian-api/tests -q

  echo "== meridian-cli =="
  uv run ruff format --check apps/meridian-cli/src apps/meridian-cli/tests
  uv run ruff check apps/meridian-cli/src apps/meridian-cli/tests
  uv run mypy --config-file apps/meridian-cli/pyproject.toml apps/meridian-cli/src
  uv run pytest -c apps/meridian-cli/pyproject.toml apps/meridian-cli/tests -q
}

run_web() {
  echo "== meridian-ui =="
  pnpm --filter meridian-ui lint
  pnpm --filter meridian-ui typecheck
  pnpm --filter meridian-ui test
  pnpm --filter meridian-ui build

  echo "== meridian-web =="
  pnpm --filter meridian-web lint
  pnpm --filter meridian-web typecheck
  pnpm --filter meridian-web test
  pnpm --filter meridian-web build
}

case "$TARGET" in
  all)
    run_python
    run_web
    ;;
  python) run_python ;;
  web) run_web ;;
esac
