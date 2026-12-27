#!/usr/bin/env bash
set -euo pipefail

# Rendered by scripts/deploy_azure.ps1. Secrets never enter this file: the VM uses its managed
# identity for ACR and the existing root-only environment files for application credentials.
tag="__RELEASE_TAG__"
acr_name="__ACR_NAME__"
acr_server="__ACR_SERVER__"
separation_image="${acr_server}/mtt-worker-separation:${tag}"
muscriptor_worker_image="${acr_server}/mtt-worker-muscriptor-bridge:${tag}"

runtime_env="/etc/musictotab/runtime-phase4.env"
runtime_backup="$(mktemp /etc/musictotab/.runtime-phase4.backup.XXXXXX)"
trap 'rm -f -- "$runtime_backup"' EXIT
test -f "$runtime_env"
cp "$runtime_env" "$runtime_backup"
# shellcheck disable=SC1090
source "$runtime_env"
: "${MTT_MUSCRIPTOR_IMAGE_ID:?Missing prepared MuScriptor image id}"
: "${MTT_MUSCRIPTOR_CONTAINER:?Missing prepared MuScriptor container}"

old_separation_image="$(docker container inspect --format '{{.Config.Image}}' mtt-worker-separation-phase4)"
old_muscriptor_worker_image="$(docker container inspect --format '{{.Config.Image}}' mtt-worker-muscriptor-bridge-phase4)"

registry_login() {
  az login --identity --allow-no-subscriptions --output none
  local acr_token
  acr_token="$(az acr login --name "$acr_name" --expose-token --query accessToken -o tsv)"
  printf '%s' "$acr_token" | docker login "$acr_server" \
    --username 00000000-0000-0000-0000-000000000000 --password-stdin >/dev/null
}

create_worker() {
  local name="$1" env_file="$2" image_ref="$3" image_id="$4" gpu="$5"
  local args=(create --name "$name" --label com.musictotab.runtime=split-images-phase4 \
    --network musictotab --env-file "$env_file" --restart no)
  if [ "$gpu" = true ]; then
    args+=(--gpus all)
  fi
  args+=("$image_ref")
  docker "${args[@]}" >/dev/null
  test "$(docker container inspect --format '{{.Image}}' "$name")" = "$image_id"
}

remove_prepared_workers() {
  local ids
  ids="$(docker ps -aq --filter label=com.musictotab.runtime=split-images-phase4)"
  [ -z "$ids" ] || docker rm -f $ids >/dev/null
}

restore_previous_runtime() {
  local failed_exit="$?"
  trap - ERR
  echo "GPU deployment failed; restoring the previous prepared generation" >&2
  systemctl stop musictotab-gpu-phase4.service >/dev/null 2>&1 || true
  remove_prepared_workers
  docker image rm -f "$separation_image" "$muscriptor_worker_image" >/dev/null 2>&1 || true
  docker image prune -a -f >/dev/null 2>&1 || true
  registry_login
  docker pull "$old_separation_image" >/dev/null
  docker pull "$old_muscriptor_worker_image" >/dev/null
  create_worker mtt-worker-separation-phase4 \
    /etc/musictotab/worker-phase4-separation.env "$old_separation_image" \
    "$(docker image inspect --format '{{.Id}}' "$old_separation_image")" true
  create_worker mtt-worker-muscriptor-bridge-phase4 \
    /etc/musictotab/worker-phase4-muscriptor-worker.env "$old_muscriptor_worker_image" \
    "$(docker image inspect --format '{{.Id}}' "$old_muscriptor_worker_image")" false
  install -o root -g root -m 0600 "$runtime_backup" "$runtime_env"
  systemctl start musictotab-gpu-phase4.service || true
  docker logout "$acr_server" >/dev/null 2>&1 || true
  exit "$failed_exit"
}
trap restore_previous_runtime ERR

# The runtime disk keeps one prepared generation. Removing every phase-4 worker also purges
# containers left by the retired transcription runtime without relying on its historical names.
systemctl stop musictotab-gpu-phase4.service
remove_prepared_workers
docker image prune -a -f >/dev/null
available_kib="$(df --output=avail /var/lib/musictotab | tail -n 1 | tr -d ' ')"
if [ "$available_kib" -lt 41943040 ]; then
  echo "GPU preflight requires 40 GiB free; available KiB=$available_kib" >&2
  exit 1
fi

registry_login
docker pull "$separation_image"
docker pull "$muscriptor_worker_image"
separation_image_id="$(docker image inspect --format '{{.Id}}' "$separation_image")"
muscriptor_worker_image_id="$(docker image inspect --format '{{.Id}}' "$muscriptor_worker_image")"
for image_id in "$separation_image_id" "$muscriptor_worker_image_id"; do
  [[ "$image_id" == sha256:* ]]
done

create_worker mtt-worker-separation-phase4 \
  /etc/musictotab/worker-phase4-separation.env \
  "$separation_image" "$separation_image_id" true
create_worker mtt-worker-muscriptor-bridge-phase4 \
  /etc/musictotab/worker-phase4-muscriptor-worker.env \
  "$muscriptor_worker_image" "$muscriptor_worker_image_id" false

runtime_tmp="$(mktemp /etc/musictotab/.runtime-phase4.XXXXXX)"
{
  printf 'MTT_RUNTIME_VERSION=%q\n' "$tag"
  printf 'MTT_RUNTIME_PREPARED_AT=%q\n' "$(date --iso-8601=seconds)"
  printf 'MTT_WORKER_IMAGE_ID=%q\n' "$separation_image_id"
  printf 'MTT_SEPARATION_IMAGE_ID=%q\n' "$separation_image_id"
  printf 'MTT_MUSCRIPTOR_WORKER_IMAGE_ID=%q\n' "$muscriptor_worker_image_id"
  printf 'MTT_MUSCRIPTOR_IMAGE_ID=%q\n' "$MTT_MUSCRIPTOR_IMAGE_ID"
  printf 'MTT_MUSCRIPTOR_CONTAINER=%q\n' "$MTT_MUSCRIPTOR_CONTAINER"
  printf 'MTT_SEPARATION_CONTAINER=%q\n' mtt-worker-separation-phase4
  printf 'MTT_MUSCRIPTOR_WORKER_CONTAINER=%q\n' mtt-worker-muscriptor-bridge-phase4
} >"$runtime_tmp"
install -o root -g root -m 0600 "$runtime_tmp" "$runtime_env"
rm -f -- "$runtime_tmp"

# Retire the old engine from the supervisor installed on existing VMs. Fresh VMs receive the
# same two-engine supervisor from gpu-bootstrap.sh.
python3 - <<'PYTHON'
from pathlib import Path

path = Path("/usr/local/lib/musictotab/gpu_phase2_supervisor.py")
text = path.read_text(encoding="utf-8")
text = "\n".join(line for line in text.splitlines() if '"basic_pitch:' not in line) + "\n"
text = text.replace(
    '''    if engine == "basic_pitch":
        instrument = str(demand.get("required_instrument") or "piano")
        instrument = instrument if instrument in {"piano", "guitar"} else "piano"
        return f"basic_pitch:{instrument}", engine
''',
    "",
)
path.write_text(text, encoding="utf-8")
PYTHON
sed -i -E 's/ mtt-worker-basic-pitch-(piano|guitar)-phase4//g' \
  /etc/systemd/system/musictotab-gpu-phase4.service
systemctl daemon-reload

systemctl enable musictotab-gpu-phase4.service >/dev/null
systemctl start musictotab-gpu-phase4.service
sleep 5
test "$(systemctl is-active musictotab-gpu-phase4.service)" = active

trap - ERR
docker logout "$acr_server" >/dev/null 2>&1 || true
echo "RUNTIME_VERSION=$tag"
echo "SEPARATION_IMAGE=$separation_image $separation_image_id"
echo "MUSCRIPTOR_WORKER_IMAGE=$muscriptor_worker_image $muscriptor_worker_image_id"
docker container inspect \
  mtt-worker-separation-phase4 \
  mtt-worker-muscriptor-bridge-phase4 \
  --format '{{.Name}} {{.Config.Image}} {{.Image}}'
