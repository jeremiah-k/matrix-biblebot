#!/usr/bin/env bash
set -euo pipefail

repo_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
runtime_dir="$(mktemp -d)"
container_id=
cleanup() {
  local status=$?
  if [[ -n "$container_id" ]]; then
    if ((status != 0)); then
      docker logs --tail 120 "$container_id" >&2 || true
    fi
    docker rm -f "$container_id" >/dev/null || true
  fi
  rm -rf -- "$runtime_dir"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

mkdir "$runtime_dir/synapse"
cp "$repo_dir/tests/matrix_integration/homeserver.yaml" "$runtime_dir/synapse/"
# Run with the invoking UID so the temporary database and signing key can be removed.
container_id="$(docker run --detach --init --user "$(id -u):$(id -g)" \
  --publish '127.0.0.1::8008' \
  --mount "type=bind,source=$runtime_dir/synapse,target=/data" \
  --entrypoint /bin/sh \
  --workdir /data \
  'ghcr.io/element-hq/synapse:v1.166.0@sha256:2cdc84f1de4687af89e4b7b1fe7b5f93e0ee7913243b63f79b05319cb6a8f525' \
  -ec 'python -m synapse.app.homeserver --generate-keys -c /data/homeserver.yaml
       exec python -m synapse.app.homeserver -c /data/homeserver.yaml')"
homeserver="http://$(docker port "$container_id" 8008/tcp)"

# Run outside the checkout so personal .env files are never loaded.
cd "$runtime_dir"
BIBLEBOT_HOME="$runtime_dir/bot" uv run --project "$repo_dir" --locked --no-sync \
  python "$repo_dir/tests/matrix_integration/round_trip.py" "$homeserver"
