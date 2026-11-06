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
  # here rather than per package.
  uv run lint-imports --config packages/meridian-core/pyproject.toml
  uv run pytest -c packages/meridian-core/pyproject.toml packages/meridian-core/tests -q

  echo "== meridian-store =="
  uv run ruff format --check packages/meridian-store/src packages/meridian-store/tests
  uv run ruff check packages/meridian-store/src packages/meridian-store/tests
  uv run mypy --config-file packages/meridian-store/pyproject.toml packages/meridian-store/src
  uv run pytest -c packages/meridian-store/pyproject.toml packages/meridian-store/tests -q

  echo "== meridian-integrations =="
  uv run ruff format --check \
    packages/meridian-integrations/src packages/meridian-integrations/tests
  uv run ruff check packages/meridian-integrations/src packages/meridian-integrations/tests
  uv run mypy --config-file packages/meridian-integrations/pyproject.toml \
    packages/meridian-integrations/src
  uv run pytest -c packages/meridian-integrations/pyproject.toml \
    packages/meridian-integrations/tests -q

  echo "== meridian-router =="
  uv run ruff format --check packages/meridian-router/src packages/meridian-router/tests
  uv run ruff check packages/meridian-router/src packages/meridian-router/tests
  uv run mypy --config-file packages/meridian-router/pyproject.toml packages/meridian-router/src
  uv run pytest -c packages/meridian-router/pyproject.toml packages/meridian-router/tests -q

  echo "== meridian-cli =="
  uv run ruff format --check packages/meridian-cli/src packages/meridian-cli/tests
  uv run ruff check packages/meridian-cli/src packages/meridian-cli/tests
  uv run mypy --config-file packages/meridian-cli/pyproject.toml packages/meridian-cli/src
  uv run pytest -c packages/meridian-cli/pyproject.toml packages/meridian-cli/tests -q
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
