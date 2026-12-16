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

# DEC-0015: the tests need a throwaway Postgres. A set MERIDIAN_TEST_DSN is used as is;
# otherwise start one container and stop it when the script exits. CI sets
# MERIDIAN_SKIP_TEST_DB: the tests that need the database then skip.
ensure_test_db() {
  [ -n "${MERIDIAN_TEST_DSN:-}" ] && return 0
  if [ -n "${MERIDIAN_SKIP_TEST_DB:-}" ]; then
    echo "MERIDIAN_SKIP_TEST_DB is set: the database tests skip"
    return 0
  fi
  docker run -d --rm --name meridian-check-pg \
    -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=meridian_test \
    -p 127.0.0.1::5432 pgvector/pgvector:pg18 > /dev/null
  trap 'docker stop meridian-check-pg > /dev/null 2>&1 || true' EXIT
  local port
  port="$(docker port meridian-check-pg 5432/tcp | head -n 1 | sed 's/.*://')"
  # Probe over TCP: the image's temporary init server listens on the unix socket only.
  local tries=0
  until docker exec meridian-check-pg pg_isready -h 127.0.0.1 -U postgres -d meridian_test > /dev/null 2>&1; do
    tries=$((tries + 1))
    if [ "$tries" -ge 60 ]; then
      echo "meridian-check-pg did not become ready in 60 s" >&2
      docker logs meridian-check-pg >&2 || true
      exit 1
    fi
    sleep 1
  done
  docker exec meridian-check-pg psql -U postgres -d meridian_test \
    -c 'CREATE EXTENSION IF NOT EXISTS vector' > /dev/null
  export MERIDIAN_TEST_DSN="postgresql://postgres:postgres@127.0.0.1:${port}/meridian_test"
}

run_python() {
  ensure_test_db
  echo "== meridian-core =="
  uv run ruff format --check packages/meridian-core/src packages/meridian-core/tests packages/meridian-core/evals
  uv run ruff check packages/meridian-core/src packages/meridian-core/tests packages/meridian-core/evals
  # `mypy src` is the strict-mode contract; tests are not otherwise type-checked.
  uv run mypy --config-file packages/meridian-core/pyproject.toml packages/meridian-core/src
  # ARCHITECTURE §3's import-linter contracts are declared in this package's
  # pyproject.toml and cover the whole `meridian` namespace, so they run once
  # here rather than per member.
  uv run lint-imports --config packages/meridian-core/pyproject.toml
  # Each integration test migrates its own scratch schema, so the tests run in parallel
  # workers; 8 at most keeps the pooled connections under Postgres's default limit of 100.
  uv run pytest -c packages/meridian-core/pyproject.toml packages/meridian-core/tests -q -n auto --maxprocesses 8

  echo "== meridian-api =="
  uv run ruff format --check apps/meridian-api/src apps/meridian-api/tests
  uv run ruff check apps/meridian-api/src apps/meridian-api/tests
  uv run mypy --config-file apps/meridian-api/pyproject.toml apps/meridian-api/src
  uv run pytest -c apps/meridian-api/pyproject.toml apps/meridian-api/tests -q -n auto --maxprocesses 8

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
  # The generated client types must match openapi.json, or tsc passes on stale types.
  local fresh
  fresh="$(mktemp)"
  (cd apps/meridian-web && pnpm exec openapi-typescript openapi.json -o "$fresh" > /dev/null)
  cmp -s "$fresh" apps/meridian-web/src/lib/generated/api.d.ts \
    || { rm -f "$fresh"; echo "api.d.ts is stale: run pnpm --filter meridian-web gen:api" >&2; exit 1; }
  rm -f "$fresh"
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
