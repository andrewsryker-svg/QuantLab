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
runner_user="$(id -u):$(id -g)"
platform=(--platform linux/amd64)

cleanup() {
    result=$?
    trap - EXIT
    set +e
    for name in "$app" "$worker" "$database" "$identity"; do
        if docker container inspect "$name" >/dev/null 2>&1; then
            docker logs "$name" >"$log_dir/${name#"$prefix-"}".log 2>&1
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
    docker run --rm "${platform[@]}" --network none --entrypoint /opt/quantlab/bin/quantlab "$image" \
        --dashboard-json 125 0.05 0.2 1 40 77 12 >"$log_dir/cpp-$run.json"
done
cmp "$log_dir/cpp-first.json" "$log_dir/cpp-second.json"

mount_script=(--mount "type=bind,src=$script_dir/image_smoke.py,dst=/smoke.py,readonly")
run_python() {
    docker run --rm "${platform[@]}" "${mount_script[@]}" --entrypoint python "$@"
}
run_python --network none --user "$runner_user" \
    --mount "type=bind,src=$temp,dst=/fixtures" "$image" /smoke.py prepare

docker network create --internal "$network" >/dev/null
password=$(openssl rand -hex 24)
db_env=(--env "QUANTLAB_POSTGRES_DSN=postgresql://quantlab:$password@db.test:5432/rehearsal" --env PGSSLMODE=disable)
docker run -d "${platform[@]}" --name "$database" --network "$network" --network-alias db.test \
    --env POSTGRES_USER=quantlab --env "POSTGRES_PASSWORD=$password" --env POSTGRES_DB=rehearsal \
    postgres:17-bookworm >/dev/null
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
docker run -d "${platform[@]}" --name "$app" --network "$network" --network-alias app.test \
    "${db_env[@]}" --env QUANTLAB_PUBLIC_ORIGIN=https://app.test \
    --env QUANTLAB_AUTH0_CLIENT_ID=rehearsal-client --env QUANTLAB_OIDC_ISSUER=https://identity.test:8443/ \
    --env QUANTLAB_OIDC_JWKS_URL=https://identity.test:8443/jwks.json \
    --env QUANTLAB_OIDC_AUDIENCE=quantlab-container-rehearsal --env "QUANTLAB_API_ROLES=$role_map" \
    --env SSL_CERT_FILE=/trust/ca.pem --env QUANTLAB_MARKET_DATA_DIR=/market \
    --mount "type=bind,src=$temp/trust,dst=/trust,readonly" \
    --mount "type=bind,src=$temp/market,dst=/market,readonly" "$image" >/dev/null

run_python --network "$network" "$image" /smoke.py before-init
run_python --network "$network" "${db_env[@]}" "$image" -m intelligence.pilot init
run_python --network "$network" "${db_env[@]}" "$image" /smoke.py seed
docker run -d "${platform[@]}" --name "$worker" --network "$network" "${db_env[@]}" \
    --entrypoint python "$image" -m intelligence.pilot worker >/dev/null
run_python --network "$network" --user "$runner_user" \
    --mount "type=bind,src=$temp/signing,dst=/fixtures/signing,readonly" "$image" /smoke.py smoke
docker stop "$worker" "$database" >/dev/null
run_python --network "$network" "$image" /smoke.py outage
printf 'Production image rehearsal passed.\n'
