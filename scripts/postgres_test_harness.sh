#!/usr/bin/env bash
set -Eeuo pipefail

# The distributed CI control plane must coordinate heavy PostgreSQL work, not
# execute it locally. Presence of the orchestrator marks this host as a control
# plane. Break-glass local execution requires an explicit operator override.
if command -v andy-ci-distributed >/dev/null 2>&1 \
   && [ "${ATTENTION_ROUTER_ALLOW_LOCAL_HEAVY_TESTS:-0}" != "1" ]; then
  cat >&2 <<EOF
LOCAL_HEAVY_POSTGRES_BLOCKED
This host has the distributed CI control plane installed.
Publish the candidate feature-branch SHA and run:
  andy-ci-distributed <40-char-sha> postgres
Set ATTENTION_ROUTER_ALLOW_LOCAL_HEAVY_TESTS=1 only for an explicitly authorized break-glass local run.
EOF
  exit 78
fi
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# Use the exact pgvector-capable PG16 image only when the schema requires it.
DEFAULT_POSTGRES_TEST_IMAGE="postgres:16-alpine"
if [[ -f "$ROOT_DIR/alembic/versions/0065_conversation_vectors.py" ]]; then
  DEFAULT_POSTGRES_TEST_IMAGE="pgvector/pgvector@sha256:484e838076e04939d27d3e176e91c86eea96236126023be8d3059761122e579f"
fi
PG_IMAGE="${POSTGRES_TEST_IMAGE:-$DEFAULT_POSTGRES_TEST_IMAGE}"
RUNNER_IMAGE="${POSTGRES_TEST_RUNNER_IMAGE:-attention-router-test-runner:public-local}"
PG="attention-router-pg-test-${RANDOM}-${RANDOM}"; RUNNER="attention-router-test-runner-${RANDOM}-${RANDOM}"; NETWORK="attention-router-test-net-${RANDOM}-${RANDOM}"
USER_NAME="ar_test"; DB_NAME="attention_router_test"; PASSWORD="$(openssl rand -hex 24)"; TARGET="${POSTGRES_TEST_TARGET:-head}"
cleanup() {
  local rc=$?
  local cleanup_failed=0
  local name identity owner object_id matches
  trap - EXIT
  if ! docker info >/dev/null 2>&1; then
    echo "CI_POSTGRES_CLEANUP_UNVERIFIED" >&2
    exit 70
  fi
  for name in "$RUNNER" "$PG"; do
    if identity=$(docker inspect --format '{{.Id}}|{{ index .Config.Labels "com.escossio.ci.harness-run" }}' "$name" 2>/dev/null); then
      object_id=${identity%%|*}
      owner=${identity#*|}
      if [[ -n "$object_id" && "$owner" == "$PG" ]]; then
        docker rm -fv "$object_id" >/dev/null 2>&1 || cleanup_failed=1
      else
        cleanup_failed=1
      fi
    elif matches=$(docker ps -a --filter "name=^/${name}$" --format '{{.Names}}' 2>/dev/null); then
      [[ -z "$matches" ]] || cleanup_failed=1
    else
      cleanup_failed=1
    fi
  done
  if identity=$(docker network inspect --format '{{.Id}}|{{ index .Labels "com.escossio.ci.harness-run" }}' "$NETWORK" 2>/dev/null); then
    object_id=${identity%%|*}
    owner=${identity#*|}
    if [[ -n "$object_id" && "$owner" == "$PG" ]]; then
      docker network rm "$object_id" >/dev/null 2>&1 || cleanup_failed=1
    else
      cleanup_failed=1
    fi
  elif matches=$(docker network ls --filter "name=^${NETWORK}$" --format '{{.Name}}' 2>/dev/null); then
    [[ -z "$matches" ]] || cleanup_failed=1
  else
    cleanup_failed=1
  fi
  if (( cleanup_failed )); then
    echo "CI_POSTGRES_CLEANUP_UNVERIFIED" >&2
    rc=70
  fi
  exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
docker image inspect "$PG_IMAGE" >/dev/null 2>&1 || docker pull "$PG_IMAGE" >/dev/null
docker network create --label "com.escossio.ci.harness-run=$PG" "$NETWORK" >/dev/null
BUILD_SHA="$(git -C "$ROOT_DIR" rev-parse HEAD 2>/dev/null || echo unknown)"
docker build --quiet --build-arg ATTENTION_ROUTER_BUILD_SHA="$BUILD_SHA" -t "$RUNNER_IMAGE" "$ROOT_DIR" >/dev/null
docker run -d --name "$PG" --label "com.escossio.ci.harness=postgres-test" --label "com.escossio.ci.harness-run=$PG" --label "com.escossio.ci.sha=$BUILD_SHA" --network "$NETWORK" --network-alias postgres -e POSTGRES_USER="$USER_NAME" -e POSTGRES_PASSWORD="$PASSWORD" -e POSTGRES_DB="$DB_NAME" --health-cmd="pg_isready -U $USER_NAME -d $DB_NAME" --health-interval=1s --health-timeout=2s --health-retries=30 "$PG_IMAGE" >/dev/null
for _ in $(seq 1 60); do [ "$(docker inspect -f '{{.State.Health.Status}}' "$PG" 2>/dev/null || true)" = healthy ] && break; sleep 1; done
[ "$(docker inspect -f '{{.State.Health.Status}}' "$PG")" = healthy ] || exit 1
case "$TARGET" in 0023|rehearsal|zero|legacy) REVISION=0023_human_execution_auth ;; 0025|head|newhea) REVISION=head ;; *) echo "Unsupported POSTGRES_TEST_TARGET: $TARGET" >&2; exit 2 ;; esac
DATABASE_URL="postgresql+psycopg://${USER_NAME}:${PASSWORD}@postgres:5432/${DB_NAME}"
run_runner() { docker run --rm --name "$RUNNER" --label "com.escossio.ci.harness-run=$PG" --network "$NETWORK" -e DATABASE_URL="$DATABASE_URL" -e APP_ENV=test -e PUBLIC_POSTGRES_TEST_URL="$DATABASE_URL" -e ADMIN_AUTH_ENABLED=false -e META_WEBHOOK_DISPATCH_ENABLED=false -e INTERNAL_INGRESS_HMAC_SECRET="test-only-harness-secret-012345678901234567890123" "$RUNNER_IMAGE" "$@"; }
run_runner python -m alembic upgrade "$REVISION"
if [ "$TARGET" = zero ]; then
  run_runner python -m alembic upgrade 0024_execution_intent
  run_runner python -m alembic upgrade 0025_human_auth_execution_intent
  run_runner python -c 'from sqlalchemy import create_engine,text; import os; e=create_engine(os.environ["DATABASE_URL"]); c=e.connect(); assert c.execute(text("select count(*) from human_execution_authorizations")).scalar()==0; assert c.execute(text("select count(*) from execution_intents")).scalar()==0'
fi
if [ "$TARGET" = newhea ]; then
  run_runner python -c 'from attention_router.infrastructure.db import SessionLocal; from attention_router.infrastructure.models import ExecutionIntentRow; from attention_router.platform.human_execution_authorization import prepare; from datetime import datetime,UTC; from uuid import uuid4; s=SessionLocal(); i=ExecutionIntentRow(id=str(uuid4()),idempotency_key=str(uuid4()),scope={"case":"downgrade"},scope_fingerprint=uuid4().hex,provenance={},state="FROZEN",created_at=datetime.now(UTC),frozen_at=datetime.now(UTC)); s.add(i); s.flush(); prepare(s,execution_intent_id=i.id,expected_approver="owner",ttl_seconds=300,correlation_id=str(uuid4())); s.commit()'
  set +e
  run_runner python -m alembic downgrade 0023_human_execution_auth
  result=$?
  set -e
  [ "$result" -ne 0 ] || exit 1
fi
if [ "$TARGET" = legacy ]; then
  run_runner python -c 'from sqlalchemy import create_engine,text; import os; from datetime import datetime,timezone,timedelta; e=create_engine(os.environ["DATABASE_URL"]); n=datetime.now(timezone.utc); c=e.connect(); tx=c.begin(); c.execute(text("insert into human_execution_authorizations (id,scope,scope_fingerprint,expected_approver,approval_channel,state,issued_at,expires_at,correlation_id,created_at,updated_at) values (:id,:scope,:fp,:approver,:channel,:state,:issued,:expires,:corr,:created,:updated)"),{"id":"legacy-test-auth","scope":"{}","fp":"legacy-test-fingerprint","approver":"owner","channel":"meta_whatsapp_interactive","state":"PREPARED","issued":n,"expires":n+timedelta(seconds=300),"corr":"legacy-test-correlation","created":n,"updated":n}); tx.commit()'
  run_runner python -m alembic upgrade 0024_execution_intent
  set +e
  run_runner python -m alembic upgrade 0025_human_auth_execution_intent
  result=$?
  set -e
  [ "$result" -ne 0 ] || exit 1
  run_runner python -c 'from sqlalchemy import create_engine,text; import os; e=create_engine(os.environ["DATABASE_URL"]); c=e.connect(); assert c.execute(text("select version_num from alembic_version")).scalar()=="0024_execution_intent"; assert c.execute(text("select count(*) from human_execution_authorizations")).scalar()==1; assert c.execute(text("select count(*) from execution_intents")).scalar()==0; assert not any(x["name"]=="execution_intent_id" for x in __import__("sqlalchemy").inspect(c).get_columns("human_execution_authorizations"))'
fi
if [ "$TARGET" = rehearsal ]; then
  run_runner python -m alembic upgrade 0024_execution_intent
  run_runner python -m alembic upgrade 0025_human_auth_execution_intent
  run_runner python -m alembic downgrade 0024_execution_intent
  run_runner python -m alembic downgrade 0023_human_execution_auth
  run_runner python -m alembic upgrade 0025_human_auth_execution_intent
fi
if [ "${POSTGRES_TEST_RUN:-1}" = 1 ]; then
  run_runner python -m alembic current; run_runner python -m alembic heads; run_runner python -m alembic history
  run_runner python -m alembic --version; run_runner python -m pytest --version; run_runner ruff check .; run_runner python -m pytest ${POSTGRES_TEST_SELECTOR:--m postgres} -q
fi
