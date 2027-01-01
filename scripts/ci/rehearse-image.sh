#!/usr/bin/env bash
# Use an existing production image tag, or pass the tag created by docker build.
set -euo pipefail

image=${1:?Pass the tag of a built linux/amd64 production image}
log_dir=${2:-"${TMPDIR:-/tmp}/quantlab-rehearsal-logs"}
script_dir=$(cd -- "$(dirname -- "$0")" && pwd)
mkdir -p "$log_dir"
log_dir=$(cd "$log_dir" && pwd)
temp=$(mktemp -d)
umask 022
prefix="quantlab-ci-${temp##*.}"
network="$prefix-net"
database="$prefix-db"
identity="$prefix-jwks"
app="$prefix-app"
worker="$prefix-worker"
fault="$prefix-fault"
probe="$prefix-probe"
runner_user="$(id -u):$(id -g)"
platform=(--platform linux/amd64)
constraints=(--memory 512m --memory-swap 512m --cpus 0.1 --pids-limit 64)

cleanup() {
    result=$?
    trap - EXIT
    set +e
    for name in "$app" "$worker" "$fault" "$probe" "$database" "$identity"; do
        if docker container inspect "$name" >/dev/null 2>&1; then
            docker logs "$name" >"$log_dir/${name#"$prefix-"}".log 2>&1
            if [[ "$result" != 0 && ( "$name" == "$app" || "$name" == "$fault" || "$name" == "$worker" ) ]]; then
                # Application/worker use sanitized logs. Database and identity logs stay local.
                tail -80 "$log_dir/${name#"$prefix-"}".log
            fi
            docker rm -fv "$name" >/dev/null
        fi
    done
    docker network rm "$network" >/dev/null 2>&1
    rm -rf -- "$temp"
    printf 'Container logs: %s\n' "$log_dir"
    exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

docker image inspect "$image" --format '{{.Os}}/{{.Architecture}}' | grep -Fx linux/amd64
docker run --rm "${platform[@]}" --network none --entrypoint python "$image" -m pip check
docker run --rm "${platform[@]}" --network none --entrypoint python "$image" \
    -c 'import numpy, scipy, psycopg; print("NumPy", numpy.__version__, "SciPy", scipy.__version__, "Psycopg", psycopg.__version__)'
for run in first second; do
    docker run --rm "${platform[@]}" "${constraints[@]}" --network none --entrypoint timeout "$image" \
        40s /opt/quantlab/bin/quantlab \
        --dashboard-json 125 0.05 0.2 1 40 77 12 >"$log_dir/cpp-$run.json"
done
cmp "$log_dir/cpp-first.json" "$log_dir/cpp-second.json"

mount_script=(--mount "type=bind,src=$script_dir/image_smoke.py,dst=/smoke.py,readonly")
run_python() {
    timeout --kill-after=10s 480s docker run --rm --name "$probe" "${platform[@]}" "${mount_script[@]}" --entrypoint python "$@"
}
run_python --network none --user "$runner_user" \
    --mount "type=bind,src=$temp,dst=/fixtures" "$image" /smoke.py prepare

docker network create --internal "$network" >/dev/null
password=$(openssl rand -hex 24)
background_password=$(openssl rand -hex 24)
tls_env=(--env PGSSLMODE=verify-full --env PGSSLROOTCERT=/trust/ca.pem --env QUANTLAB_REQUIRE_VERIFIED_DB_TLS=true --mount "type=bind,src=$temp/trust,dst=/trust,readonly")
db_env=(--env "QUANTLAB_POSTGRES_DSN=postgresql://quantlab:$password@db.test:5432/rehearsal" "${tls_env[@]}")
worker_env=(--env "QUANTLAB_POSTGRES_DSN=postgresql://quantlab_background:$background_password@db.test:5432/rehearsal" "${tls_env[@]}" --env QUANTLAB_ARCHIVE_STORAGE_LIMIT_BYTES=700000000 --env QUANTLAB_PILOT_BACKGROUND_ENABLED=true)
docker run -d "${platform[@]}" --name "$database" --network "$network" --network-alias db.test \
    --env POSTGRES_USER=quantlab --env "POSTGRES_PASSWORD=$password" --env POSTGRES_DB=rehearsal \
    --mount "type=bind,src=$temp/database,dst=/fixtures-db,readonly" --entrypoint bash \
    postgres:17-bookworm -c 'install -o postgres -g postgres -m 600 /fixtures-db/server-key.pem /tmp/pg-server.key && install -o postgres -g postgres -m 644 /fixtures-db/server.pem /tmp/pg-server.crt && exec docker-entrypoint.sh postgres -c ssl=on -c ssl_cert_file=/tmp/pg-server.crt -c ssl_key_file=/tmp/pg-server.key' >/dev/null
for attempt in {1..60}; do
    if docker exec "$database" pg_isready -h 127.0.0.1 -U quantlab -d rehearsal >/dev/null; then
        break
    fi
    if [[ $attempt == 60 ]]; then
        echo 'PostgreSQL did not become ready' >&2
        exit 1
    fi
    sleep 1
done

docker run -d "${platform[@]}" "${mount_script[@]}" --entrypoint python --user "$runner_user" \
    --name "$identity" --network "$network" --network-alias identity.test \
    --mount "type=bind,src=$temp/identity,dst=/fixtures/identity,readonly" \
    "$image" /smoke.py jwks >/dev/null

role_map='{"viewer":"viewer","researcher":"researcher","reviewer":"reviewer","administrator":"administrator"}'
# Invoke the image's default command exactly as the production web service does.
start_app() {
    local name=$1
    shift
    docker run -d "${platform[@]}" --name "$name" --network "$network" --network-alias app.test \
    "${constraints[@]}" --env QUANTLAB_HOSTED_LIMITS=true \
    "${db_env[@]}" --env QUANTLAB_PUBLIC_ORIGIN=https://app.test \
    --env QUANTLAB_AUTH0_CLIENT_ID=rehearsal-client --env QUANTLAB_OIDC_ISSUER=https://identity.test/ \
    --env QUANTLAB_OIDC_JWKS_URL=https://identity.test/.well-known/jwks.json \
    --env QUANTLAB_OIDC_AUDIENCE=urn:quantlab:container-rehearsal --env "QUANTLAB_API_ROLES=$role_map" \
    --env SSL_CERT_FILE=/trust/ca.pem --env QUANTLAB_MARKET_DATA_DIR=/market \
    --mount "type=bind,src=$temp/market,dst=/market,readonly" "$@" "$image" >/dev/null
}

check_limits() {
    local name=$1
    [[ $(docker inspect --format '{{.HostConfig.Memory}} {{.HostConfig.MemorySwap}} {{.HostConfig.NanoCpus}} {{.HostConfig.PidsLimit}}' "$name") == '536870912 536870912 100000000 64' ]]
    # Inspect actual Linux cgroups as well as Docker configuration. Ubuntu runners use v2.
    docker exec "$name" python -c 'from pathlib import Path; root=Path("/sys/fs/cgroup"); assert int((root/"memory.max").read_text()) == 536870912; quota, period=map(int,(root/"cpu.max").read_text().split()); assert quota * 10 == period; assert (root/"memory.swap.max").read_text().strip() == "0"; assert int((root/"pids.max").read_text()) == 64; events=dict(line.split() for line in (root/"memory.events").read_text().splitlines()); assert int(events["oom_kill"]) == 0, events; print("Linux cgroups verified: 512 MiB, 0.1 CPU, no swap, 64 tasks, zero OOM kills; memory peak bytes:", (root/"memory.peak").read_text().strip())'
}

http_check() {
    run_python --network "$network" --user "$runner_user" \
        --mount "type=bind,src=$temp/signing,dst=/fixtures/signing,readonly" "$image" /smoke.py "$1"
}

start_app "$app"
check_limits "$app"

run_python --network "$network" "$image" /smoke.py before-init
run_python --network "$network" "${db_env[@]}" "$image" -m intelligence.pilot init
run_python --network "$network" "${db_env[@]}" --env "CI_BACKGROUND_PASSWORD=$background_password" \
    --mount "type=bind,src=$script_dir/background-grants.sql,dst=/background-grants.sql,readonly" "$image" /smoke.py setup-role
run_python --network "$network" "${worker_env[@]}" "$image" /smoke.py seed
http_check smoke
run_python --network "$network" "${db_env[@]}" "$image" /smoke.py queue-second

# Inject a stalled test-only provider after a real committed claim. The deadline
# must kill the process, then the real production bounded CLI must recover it.
interruption=0
docker run "${platform[@]}" "${mount_script[@]}" --name "$worker" --network "$network" "${worker_env[@]}" \
    --entrypoint timeout "$image" --kill-after=2s 15s python /smoke.py interrupt || interruption=$?
[[ "$interruption" == 124 ]]
run_python --network "$network" "${db_env[@]}" "$image" /smoke.py interrupted
docker run --rm "${platform[@]}" --network "$network" "${worker_env[@]}" --entrypoint timeout "$image" \
    --kill-after=10s 120s python -m intelligence.pilot worker-once --max-jobs 1
run_python --network "$network" "${db_env[@]}" "$image" /smoke.py bounded
http_check review
check_limits "$app"
docker stop "$database" >/dev/null
http_check outage
docker start "$database" >/dev/null
http_check restart
docker restart "$app" >/dev/null
http_check restart
check_limits "$app"

# Use separate fault profiles, with the same actual production entrypoint and
# identical container constraints. The artificial engine exists only in CI.
docker stop "$app" >/dev/null
start_app "$fault" --env QUANTLAB_QUANT_MAX_TIMEOUT_SECONDS=8 --env QUANTLAB_ENGINE=/slow-engine \
    --mount "type=bind,src=$temp/slow-engine,dst=/slow-engine,readonly"
http_check fault-timeout
docker exec "$fault" test -f /tmp/quantlab-ci-engine-started
docker exec "$fault" python -c $'from pathlib import Path\nfor p in Path("/proc").glob("[0-9]*/cmdline"):\n    try:\n        assert not p.read_bytes().startswith(b"sleep\\x0060\\x00"), "orphaned slow engine"\n    except (FileNotFoundError, ProcessLookupError):\n        pass'
check_limits "$fault"
docker rm -f "$fault" >/dev/null
start_app "$fault" --env QUANTLAB_QUANT_MAX_MEMORY_MB=16
http_check fault-memory
check_limits "$fault"
printf 'Production image rehearsal passed.\n'
