#!/usr/bin/env bash
set -euo pipefail

# Este script sólo prepara el host y deja instalados dos comandos:
# - musictotab-gpu-prepare-phase1: obtiene secretos/imágenes durante un despliegue mantenido.
# - musictotab-gpu-start-phase1: arranque normal, completamente local salvo la telemetría.
# La preparación no se ejecuta desde customData porque los roles RBAC de la identidad de la VM
# se asignan después de crear el recurso.

data_device=/dev/disk/azure/scsi1/lun0
for attempt in $(seq 1 30); do
  [ -b "$data_device" ] && break
  if [ "$attempt" -eq 30 ]; then
    echo "No se encontró el disco de datos GPU" >&2
    exit 1
  fi
  sleep 2
done

if ! blkid "$data_device" >/dev/null 2>&1; then
  mkfs.ext4 -F "$data_device"
fi
data_uuid="$(blkid -s UUID -o value "$data_device")"
install -d -m 0750 /var/lib/musictotab
grep -qE "^UUID=${data_uuid}[[:space:]]+/var/lib/musictotab[[:space:]]" /etc/fstab || \
  printf 'UUID=%s /var/lib/musictotab ext4 defaults,nofail 0 2\n' "$data_uuid" >>/etc/fstab
mountpoint -q /var/lib/musictotab || mount /var/lib/musictotab
install -d -m 0710 /var/lib/musictotab/docker /var/lib/musictotab/containerd
install -d -m 0750 /etc/musictotab
# La imagen MuScriptor se ejecuta sin privilegios (UID/GID 10001). El bind mount
# sustituye los permisos definidos dentro de la imagen, por lo que el directorio
# persistente debe pertenecer explícitamente a ese usuario también en el host.
install -d -m 0750 -o 10001 -g 10001 /var/lib/musictotab/hf-cache

# Algunas imágenes HPC elevan este periodo a 300 s. Eso no afecta al trabajo musical, pero hace
# que Run Command y el resto de extensiones tarden casi cinco minutos en recibir cada Goal State.
# El valor recomendado y predeterminado por WALinuxAgent es 6 s. No se reinicia el agente desde
# customData: el despliegue mantenido o el siguiente boot aplicarán el cambio de forma segura.
if [ -f /etc/waagent.conf ]; then
  if grep -qE '^Extensions\.GoalStatePeriod[[:space:]]*=' /etc/waagent.conf; then
    sed -i -E 's/^Extensions\.GoalStatePeriod[[:space:]]*=.*/Extensions.GoalStatePeriod=6/' \
      /etc/waagent.conf
  else
    printf '\nExtensions.GoalStatePeriod=6\n' >>/etc/waagent.conf
  fi
fi

install -d -m 0755 /etc/docker
python3 - <<'PY'
import json
from pathlib import Path

path = Path("/etc/docker/daemon.json")
try:
    config = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
except json.JSONDecodeError:
    config = {}
config["data-root"] = "/var/lib/musictotab/docker"
path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
PY

install -d -m 0755 /etc/containerd
if [ ! -s /etc/containerd/config.toml ]; then
  containerd config default >/etc/containerd/config.toml
fi
if grep -qE '^root[[:space:]]*=' /etc/containerd/config.toml; then
  sed -i -E 's#^root[[:space:]]*=.*#root = "/var/lib/musictotab/containerd"#' /etc/containerd/config.toml
else
  sed -i '1i root = "/var/lib/musictotab/containerd"' /etc/containerd/config.toml
fi

install -d -m 0755 /etc/systemd/system/docker.service.d /etc/systemd/system/containerd.service.d
cat >/etc/systemd/system/docker.service.d/musictotab-data.conf <<'UNIT'
[Unit]
RequiresMountsFor=/var/lib/musictotab
After=var-lib-musictotab.mount
UNIT
cat >/etc/systemd/system/containerd.service.d/musictotab-data.conf <<'UNIT'
[Unit]
RequiresMountsFor=/var/lib/musictotab
After=var-lib-musictotab.mount
UNIT
systemctl daemon-reload
timeout 60s systemctl restart containerd docker

if ! command -v az >/dev/null 2>&1; then
  curl -sL https://aka.ms/InstallAzureCLIDeb | bash
fi

cat >/usr/local/sbin/musictotab-gpu-start-phase1 <<'SCRIPT'
#!/usr/bin/env bash
set -euo pipefail

log() { logger -t musictotab-gpu-phase1 "$*"; echo "$*"; }

event_buffer=/run/musictotab-boot-events.tsv
runtime_env=/etc/musictotab/runtime-phase1.env
compute_env=/etc/musictotab/compute-phase1.env
: >"$event_buffer"

require_root_config() {
  local path="$1"
  local metadata
  [ -f "$path" ] || { log "Falta el runtime preparado: $path"; return 1; }
  metadata="$(stat -c '%u:%g:%a' "$path")"
  case "$metadata" in
    0:0:600|0:0:400) ;;
    *) log "Permisos inseguros en $path ($metadata; se requiere root:root y 0600/0400)"; return 1 ;;
  esac
}

require_root_config "$runtime_env"
require_root_config "$compute_env"
# shellcheck disable=SC1090
source "$runtime_env"
# shellcheck disable=SC1090
source "$compute_env"
: "${MTT_BOOT_COMPUTE_TOKEN:?Falta MTT_BOOT_COMPUTE_TOKEN}"
: "${MTT_WORKER_CONTAINER:?Falta MTT_WORKER_CONTAINER}"
: "${MTT_WORKER_IMAGE_ID:?Falta MTT_WORKER_IMAGE_ID}"
: "${MTT_MUSCRIPTOR_CONTAINER:?Falta MTT_MUSCRIPTOR_CONTAINER}"
: "${MTT_MUSCRIPTOR_IMAGE_ID:?Falta MTT_MUSCRIPTOR_IMAGE_ID}"

record_event() {
  local name="$1"
  local occurred_at="$2"
  local service="${3:-}"
  printf '%s\t%s\t%s\n' "$name" "$occurred_at" "$service" >>"$event_buffer"
}

systemd_event() {
  local name="$1"
  local unit="$2"
  local entered=""
  entered="$(systemctl show "$unit" --property=ActiveEnterTimestamp --value 2>/dev/null || true)"
  if [ -n "$entered" ] && [ "$entered" != "n/a" ]; then
    record_event "$name" "$(date --date="$entered" --iso-8601=seconds)" "$unit"
  fi
}

flush_events() {
  MTT_BOOT_EVENT_BUFFER="$event_buffer" MTT_BOOT_COMPUTE_TOKEN="$MTT_BOOT_COMPUTE_TOKEN" python3 - <<'PY'
import json
import os
import time
import urllib.request
from pathlib import Path

buffer = Path(os.environ["MTT_BOOT_EVENT_BUFFER"])
headers = {"Authorization": f"Bearer {os.environ['MTT_BOOT_COMPUTE_TOKEN']}"}
demand_url = "__API_URL__/v1/system/compute-demand"
status_url = "__API_URL__/v1/system/compute-status"
demand = None
for _ in range(4):
    try:
        request = urllib.request.Request(demand_url, headers=headers)
        with urllib.request.urlopen(request, timeout=3) as response:
            demand = json.loads(response.read())
        if demand.get("boot_id"):
            break
    except Exception:
        pass
    time.sleep(1)
if not demand or not demand.get("boot_id"):
    raise RuntimeError("La API no publicó boot_id para los hitos del guest")
lines = buffer.read_text(encoding="utf-8").splitlines() if buffer.exists() else []
for line in lines:
    name, occurred_at, service = (line.split("\t", 2) + [""])[:3]
    payload = {
        "state": "booting",
        "event": name,
        "boot_id": demand["boot_id"],
        "job_ids": demand.get("job_ids", []),
        "occurred_at": occurred_at,
        "source": "guest",
        "details": {"service": service, "runtime": "prepared-phase1"},
    }
    request = urllib.request.Request(
        status_url,
        data=json.dumps(payload).encode("utf-8"),
        headers={**headers, "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=3) as response:
        response.read()
buffer.write_text("", encoding="utf-8")
Path("/run/musictotab-boot-id").write_text(str(demand["boot_id"]), encoding="utf-8")
PY
}

report_boot_failure() {
  local exit_code="$?"
  MTT_BOOT_COMPUTE_TOKEN="$MTT_BOOT_COMPUTE_TOKEN" MTT_BOOT_EXIT_CODE="$exit_code" python3 - <<'PY' || true
import json
import os
import urllib.request

headers = {"Authorization": f"Bearer {os.environ['MTT_BOOT_COMPUTE_TOKEN']}"}
try:
    request = urllib.request.Request("__API_URL__/v1/system/compute-demand", headers=headers)
    with urllib.request.urlopen(request, timeout=3) as response:
        demand = json.loads(response.read())
    payload = {
        "state": "error",
        "job_ids": demand.get("job_ids", []),
        "boot_id": demand.get("boot_id"),
        "source": "guest",
        "message": f"El runtime GPU preparado falló (exit {os.environ['MTT_BOOT_EXIT_CODE']})",
    }
    request = urllib.request.Request(
        "__API_URL__/v1/system/compute-status",
        data=json.dumps(payload).encode("utf-8"),
        headers={**headers, "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=3) as response:
        response.read()
except Exception:
    pass
PY
  exit "$exit_code"
}
trap report_boot_failure ERR

systemd_event guest_agent_ready walinuxagent.service
install -d -m 0750 /var/lib/musictotab
if ! mountpoint -q /var/lib/musictotab; then
  timeout 30s mount /var/lib/musictotab
fi
record_event data_disk_mounted "$(date --iso-8601=seconds)" var-lib-musictotab.mount

wait_nvidia() {
  for attempt in $(seq 1 30); do
    if timeout 5s nvidia-smi >/dev/null 2>&1; then
      record_event nvidia_ready "$(date --iso-8601=seconds)" nvidia-smi
      return 0
    fi
    [ "$attempt" -lt 30 ] || { log "NVIDIA no está disponible tras 150 segundos"; return 1; }
    sleep 5
  done
}

wait_docker() {
  timeout 30s systemctl start containerd.service
  timeout 30s systemctl start docker.service
  for attempt in $(seq 1 30); do
    if timeout 5s docker info >/dev/null 2>&1; then
      record_event docker_ready "$(date --iso-8601=seconds)" docker.service
      return 0
    fi
    [ "$attempt" -lt 30 ] || { log "Docker no está disponible tras 150 segundos"; return 1; }
    sleep 5
  done
}

wait_nvidia & nvidia_pid=$!
wait_docker & docker_pid=$!
wait "$nvidia_pid"
wait "$docker_pid"
flush_events || log "No se pudieron publicar todavía los hitos iniciales"

verify_container() {
  local container="$1"
  local expected_image_id="$2"
  local actual_image_id
  actual_image_id="$(docker container inspect --format '{{.Image}}' "$container" 2>/dev/null)" || {
    log "No existe el contenedor preparado $container"
    return 1
  }
  if [ "$actual_image_id" != "$expected_image_id" ]; then
    log "Imagen inesperada en $container: $actual_image_id (esperada $expected_image_id)"
    return 1
  fi
}

verify_container "$MTT_MUSCRIPTOR_CONTAINER" "$MTT_MUSCRIPTOR_IMAGE_ID"
verify_container "$MTT_WORKER_CONTAINER" "$MTT_WORKER_IMAGE_ID"
docker start "$MTT_MUSCRIPTOR_CONTAINER" "$MTT_WORKER_CONTAINER" >/dev/null
for container in "$MTT_MUSCRIPTOR_CONTAINER" "$MTT_WORKER_CONTAINER"; do
  [ "$(docker container inspect --format '{{.State.Running}}' "$container")" = "true" ] || {
    log "El contenedor $container no quedó en ejecución"
    exit 1
  }
done
record_event engine_process_started "$(date --iso-8601=seconds)" "$MTT_WORKER_CONTAINER"
flush_events || log "No se pudo publicar inmediatamente engine_process_started"
trap - ERR
log "Contenedores GPU preparados iniciados"
SCRIPT
chmod 0750 /usr/local/sbin/musictotab-gpu-start-phase1

cat >/usr/local/sbin/musictotab-gpu-prepare-phase1 <<'SCRIPT'
#!/usr/bin/env bash
set -euo pipefail

log() { logger -t musictotab-gpu-prepare-phase1 "$*"; echo "$*"; }
[ "$(id -u)" -eq 0 ] || { log "La preparación requiere root"; exit 1; }
mountpoint -q /var/lib/musictotab || timeout 30s mount /var/lib/musictotab
timeout 30s systemctl start containerd.service
timeout 30s systemctl start docker.service
timeout 10s docker info >/dev/null
az login --identity --allow-no-subscriptions --output none

read_secret() {
  local secret_name="$1"
  local value=""
  for attempt in $(seq 1 24); do
    value="$(az keyvault secret show --vault-name '__KEY_VAULT_NAME__' --name "$secret_name" --query value -o tsv 2>/dev/null || true)"
    if [ -n "$value" ]; then
      printf '%s' "$value"
      return 0
    fi
    sleep 5
  done
  log "No se pudo leer el secreto $secret_name"
  return 1
}

database_url="$(read_secret database-url)"
jwt_secret="$(read_secret jwt-secret)"
compute_token="$(read_secret compute-control-token)"
hf_token="$(read_secret huggingface-token)"

prepare_dir="$(mktemp -d /etc/musictotab/.phase1-prepare.XXXXXX)"
cleanup() { rm -rf -- "$prepare_dir"; }
trap cleanup EXIT
umask 077
cat >"$prepare_dir/worker.env" <<ENV
MTT_ENVIRONMENT=production
MTT_DATABASE_URL=${database_url}
MTT_QUEUE_BACKEND=database
MTT_JWT_SECRET=${jwt_secret}
MTT_COOKIE_SECURE=true
MTT_CORS_ORIGINS=["__WEB_URL__"]
MTT_STORAGE_BACKEND=azure_blob
MTT_AZURE_STORAGE_ACCOUNT_URL=__STORAGE_URL__
MTT_AZURE_STORAGE_CONTAINER=mtt-artifacts
MTT_RETENTION_DERIVED_DAYS=30
MTT_QUALITY_PROFILE_ENABLED=true
MTT_DEFAULT_SEPARATION_PROFILE=quality
MTT_COMPUTE_BACKEND=cuda
MTT_COMPUTE_CONTROL_BACKEND=webhook
MTT_COMPUTE_CONTROL_URL=__FUNCTION_URL__/api/activate
MTT_COMPUTE_CONTROL_TOKEN=${compute_token}
MTT_COMPUTE_STATUS_URL=__API_URL__/v1/system/compute-status
MTT_COMPUTE_IDLE_SECONDS=300
MTT_QUEUE_NAME=mtt:queue:quality
MTT_WORKER_ID=worker-quality-gpu
MTT_WORKER_MAX_JOBS=1
MTT_WORKER_JOB_TIMEOUT_SECONDS=7500
MTT_WORKER_STAGE_STALE_SECONDS=180
MTT_WORK_DIR=/tmp/mtt-work
MTT_MUSCRIPTOR_ENABLED=true
MTT_MUSCRIPTOR_BASE_URL=http://muscriptor:8222
MTT_MUSCRIPTOR_DEVICE=cuda
MTT_MUSCRIPTOR_TIMEOUT_SECONDS=7200
MTT_MUSCRIPTOR_STARTUP_TIMEOUT_SECONDS=900
ENV
cat >"$prepare_dir/muscriptor.env" <<ENV
HF_TOKEN=${hf_token}
HUGGING_FACE_HUB_TOKEN=${hf_token}
HF_HOME=/models/huggingface
MTT_MUSCRIPTOR_DEVICE=cuda
ENV
printf 'MTT_BOOT_COMPUTE_TOKEN=%q\n' "$compute_token" >"$prepare_dir/compute.env"

acr_token="$(az acr login --name '__ACR_NAME__' --expose-token --query accessToken -o tsv)"
printf '%s' "$acr_token" | docker login '__ACR_SERVER__' \
  --username 00000000-0000-0000-0000-000000000000 --password-stdin >/dev/null
docker pull '__MUSCRIPTOR_IMAGE__'
docker pull '__WORKER_IMAGE__'
muscriptor_image_id="$(docker image inspect --format '{{.Id}}' '__MUSCRIPTOR_IMAGE__')"
worker_image_id="$(docker image inspect --format '{{.Id}}' '__WORKER_IMAGE__')"
[[ "$muscriptor_image_id" == sha256:* ]] || { log "Checksum MuScriptor inválido"; exit 1; }
[[ "$worker_image_id" == sha256:* ]] || { log "Checksum worker inválido"; exit 1; }
docker logout '__ACR_SERVER__' >/dev/null 2>&1 || true
[ ! -f /root/.docker/config.json ] || chmod 0600 /root/.docker/config.json

docker network inspect musictotab >/dev/null 2>&1 || docker network create musictotab >/dev/null
timeout 90s systemctl stop musictotab-gpu-phase1.service >/dev/null 2>&1 || true
timeout 90s docker rm -f \
  mtt-worker-prepared mtt-muscriptor-prepared >/dev/null 2>&1 || true
docker create \
  --name mtt-muscriptor-prepared \
  --label com.musictotab.runtime=prepared-phase1 \
  --network musictotab \
  --network-alias muscriptor \
  --gpus all \
  --env-file "$prepare_dir/muscriptor.env" \
  --volume /var/lib/musictotab/hf-cache:/models/huggingface \
  --restart no \
  '__MUSCRIPTOR_IMAGE__' >/dev/null
docker create \
  --name mtt-worker-prepared \
  --label com.musictotab.runtime=prepared-phase1 \
  --network musictotab \
  --gpus all \
  --env-file "$prepare_dir/worker.env" \
  --restart no \
  '__WORKER_IMAGE__' >/dev/null

[ "$(docker container inspect --format '{{.Image}}' mtt-muscriptor-prepared)" = "$muscriptor_image_id" ]
[ "$(docker container inspect --format '{{.Image}}' mtt-worker-prepared)" = "$worker_image_id" ]
{
  printf 'MTT_RUNTIME_VERSION=%q\n' 'prepared-phase1'
  printf 'MTT_RUNTIME_PREPARED_AT=%q\n' "$(date --iso-8601=seconds)"
  printf 'MTT_MUSCRIPTOR_CONTAINER=%q\n' 'mtt-muscriptor-prepared'
  printf 'MTT_MUSCRIPTOR_IMAGE_ID=%q\n' "$muscriptor_image_id"
  printf 'MTT_MUSCRIPTOR_IMAGE_REF=%q\n' '__MUSCRIPTOR_IMAGE__'
  printf 'MTT_WORKER_CONTAINER=%q\n' 'mtt-worker-prepared'
  printf 'MTT_WORKER_IMAGE_ID=%q\n' "$worker_image_id"
  printf 'MTT_WORKER_IMAGE_REF=%q\n' '__WORKER_IMAGE__'
} >"$prepare_dir/runtime.env"

install -o root -g root -m 0600 "$prepare_dir/worker.env" /etc/musictotab/worker-phase1.env
install -o root -g root -m 0600 "$prepare_dir/muscriptor.env" /etc/musictotab/muscriptor-phase1.env
install -o root -g root -m 0600 "$prepare_dir/compute.env" /etc/musictotab/compute-phase1.env
install -o root -g root -m 0600 "$prepare_dir/runtime.env" /etc/musictotab/runtime-phase1.env

# Los contenedores ya contienen una copia de las variables en su configuración. Los ficheros
# persistentes documentan la revisión y permiten rotarla sólo durante un nuevo despliegue.
timeout 90s systemctl stop musictotab-gpu.service >/dev/null 2>&1 || true
timeout 90s docker stop -t 45 mtt-worker mtt-muscriptor >/dev/null 2>&1 || true
systemctl disable musictotab-gpu.service >/dev/null 2>&1 || true
systemctl enable musictotab-gpu-phase1.service >/dev/null
log "Runtime prepared-phase1 listo: worker=$worker_image_id muscriptor=$muscriptor_image_id"
SCRIPT
chmod 0750 /usr/local/sbin/musictotab-gpu-prepare-phase1

cat >/usr/local/sbin/musictotab-gpu-rollback-phase0 <<'SCRIPT'
#!/usr/bin/env bash
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "El rollback requiere root" >&2; exit 1; }
systemctl disable --now musictotab-gpu-phase1.service >/dev/null 2>&1 || true
if [ ! -f /etc/systemd/system/musictotab-gpu.service ]; then
  echo "No existe la unidad phase0 en este host" >&2
  exit 1
fi
systemctl enable musictotab-gpu.service >/dev/null
systemctl start musictotab-gpu.service
echo "Rollback a phase0 completado"
SCRIPT
chmod 0750 /usr/local/sbin/musictotab-gpu-rollback-phase0

cat >/etc/systemd/system/musictotab-gpu-phase1.service <<'UNIT'
[Unit]
Description=MusicToTab GPU prepared runtime (phase 1)
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/local/sbin/musictotab-gpu-start-phase1
ExecStop=-/usr/bin/docker stop -t 45 mtt-worker-prepared mtt-muscriptor-prepared
TimeoutStartSec=300
TimeoutStopSec=90

[Install]
WantedBy=multi-user.target
UNIT

install -d -m 0755 /usr/local/lib/musictotab
cat >/usr/local/lib/musictotab/gpu_phase2_supervisor.py <<'PYTHON'
"""Selecciona un único runtime GPU preparado según el trabajo persistido más antiguo."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import time
import urllib.request
from datetime import datetime
from pathlib import Path

API_URL = "__API_URL__"
TOKEN = os.environ["MTT_BOOT_COMPUTE_TOKEN"]
WORKER_IMAGE_ID = os.environ["MTT_WORKER_IMAGE_ID"]
MUSCRIPTOR_IMAGE_ID = os.environ["MTT_MUSCRIPTOR_IMAGE_ID"]
MUSCRIPTOR = os.environ["MTT_MUSCRIPTOR_CONTAINER"]
RUNTIME_VERSION = os.environ.get("MTT_RUNTIME_VERSION", "selective-phase2")
BOOT_EVENT_BUFFER = Path(
    os.environ.get("MTT_BOOT_EVENT_BUFFER", "/run/musictotab-boot-events-phase2.tsv")
)
WORKERS = {
    "separation": os.environ["MTT_SEPARATION_CONTAINER"],
    "muscriptor": os.environ["MTT_MUSCRIPTOR_WORKER_CONTAINER"],
}
WORKER_IMAGE_IDS = {
    "separation": os.environ.get("MTT_SEPARATION_IMAGE_ID", WORKER_IMAGE_ID),
    "muscriptor": os.environ.get("MTT_MUSCRIPTOR_WORKER_IMAGE_ID", WORKER_IMAGE_ID),
}
STOP = False


def log(message: str) -> None:
    print(f"{datetime.now().astimezone().isoformat()} {message}", flush=True)


def request_json(path: str, *, payload: dict[str, object] | None = None) -> dict[str, object]:
    headers = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/json"}
    data = None
    method = "GET"
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
        method = "POST"
    request = urllib.request.Request(f"{API_URL}{path}", data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=4) as response:
        return dict(json.loads(response.read()))


def docker(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", *args],
        check=check,
        capture_output=True,
        text=True,
        timeout=60,
    )


def running(container: str) -> bool:
    result = docker("inspect", "--format", "{{.State.Running}}", container, check=False)
    return result.returncode == 0 and result.stdout.strip() == "true"


def verify(container: str, expected_image_id: str) -> None:
    result = docker("inspect", "--format", "{{.Image}}", container)
    if result.stdout.strip() != expected_image_id:
        raise RuntimeError(f"Imagen inesperada en {container}: {result.stdout.strip()}")


def stop(container: str) -> None:
    if running(container):
        docker("stop", "-t", "15", container)


def report_event(
    demand: dict[str, object],
    event: str,
    *,
    engine: str | None = None,
    occurred_at: str | None = None,
    service: str | None = None,
) -> None:
    payload: dict[str, object] = {
        "state": "booting",
        "event": event,
        "source": "guest",
        "boot_id": demand.get("boot_id"),
        "job_ids": demand.get("job_ids", []),
        "occurred_at": occurred_at or datetime.now().astimezone().isoformat(),
        "details": {"runtime": RUNTIME_VERSION, "service": service or ""},
    }
    if engine:
        payload["engine"] = engine
    request_json("/v1/system/compute-status", payload=payload)


def flush_boot_events(demand: dict[str, object]) -> None:
    path = BOOT_EVENT_BUFFER
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        name, occurred_at, service = (line.split("\t", 2) + [""])[:3]
        report_event(demand, name, occurred_at=occurred_at, service=service)
    path.write_text("", encoding="utf-8")


def selector(demand: dict[str, object]) -> tuple[str, str] | None:
    engine = str(demand.get("required_engine") or "")
    if engine == "muscriptor":
        return "muscriptor", engine
    if engine == "separation":
        return engine, engine
    return None


def activate(target_key: str, engine: str, demand: dict[str, object]) -> None:
    target = WORKERS[target_key]
    for container in set(WORKERS.values()):
        if container != target:
            stop(container)
    if engine == "muscriptor":
        if not running(MUSCRIPTOR):
            docker("start", MUSCRIPTOR)
    else:
        stop(MUSCRIPTOR)
    if not running(target):
        docker("start", target)
    if not running(target):
        raise RuntimeError(f"El contenedor {target} no quedó en ejecución")
    report_event(demand, "engine_process_started", engine=engine, service=target)
    log(f"runtime seleccionado: {target_key} ({target})")


def stop_signal(_signum: int, _frame: object) -> None:
    global STOP
    STOP = True


def main() -> None:
    signal.signal(signal.SIGTERM, stop_signal)
    signal.signal(signal.SIGINT, stop_signal)
    verify(MUSCRIPTOR, MUSCRIPTOR_IMAGE_ID)
    for key, worker in WORKERS.items():
        verify(worker, WORKER_IMAGE_IDS[key])
    current: str | None = None
    boot_events_sent = False
    while not STOP:
        try:
            demand = request_json("/v1/system/compute-demand")
            if demand.get("demanded") and demand.get("boot_id") and not boot_events_sent:
                flush_boot_events(demand)
                boot_events_sent = True
            selected = selector(demand) if demand.get("demanded") else None
            selected_container = WORKERS[selected[0]] if selected else None
            dependency_down = bool(
                selected
                and selected[1] == "muscriptor"
                and not running(MUSCRIPTOR)
            )
            if selected and (
                selected[0] != current
                or not running(str(selected_container))
                or dependency_down
            ):
                activate(selected[0], selected[1], demand)
                current = selected[0]
        except Exception as exc:  # no se detiene un runtime sano ante un fallo de control
            log(f"selección diferida: {type(exc).__name__}: {exc}")
        for _ in range(4):
            if STOP:
                break
            time.sleep(0.5)


if __name__ == "__main__":
    main()
PYTHON
chmod 0750 /usr/local/lib/musictotab/gpu_phase2_supervisor.py

cat >/usr/local/sbin/musictotab-gpu-start-phase2 <<'SCRIPT'
#!/usr/bin/env bash
set -euo pipefail

log() { logger -t musictotab-gpu-phase2 "$*"; echo "$*"; }
event_buffer=/run/musictotab-boot-events-phase2.tsv
runtime_env=/etc/musictotab/runtime-phase2.env
compute_env=/etc/musictotab/compute-phase2.env
: >"$event_buffer"

require_root_config() {
  local path="$1" metadata
  [ -f "$path" ] || { log "Falta el runtime preparado: $path"; return 1; }
  metadata="$(stat -c '%u:%g:%a' "$path")"
  case "$metadata" in
    0:0:600|0:0:400) ;;
    *) log "Permisos inseguros en $path ($metadata)"; return 1 ;;
  esac
}

require_root_config "$runtime_env"
require_root_config "$compute_env"
# shellcheck disable=SC1090
source "$runtime_env"
# shellcheck disable=SC1090
source "$compute_env"
export MTT_BOOT_COMPUTE_TOKEN MTT_WORKER_IMAGE_ID MTT_MUSCRIPTOR_IMAGE_ID
export MTT_MUSCRIPTOR_CONTAINER MTT_SEPARATION_CONTAINER
export MTT_MUSCRIPTOR_WORKER_CONTAINER

record_event() { printf '%s\t%s\t%s\n' "$1" "$2" "${3:-}" >>"$event_buffer"; }
entered="$(systemctl show walinuxagent.service --property=ActiveEnterTimestamp --value 2>/dev/null || true)"
if [ -n "$entered" ] && [ "$entered" != "n/a" ]; then
  record_event guest_agent_ready "$(date --date="$entered" --iso-8601=seconds)" walinuxagent.service
fi
install -d -m 0750 /var/lib/musictotab
mountpoint -q /var/lib/musictotab || timeout 30s mount /var/lib/musictotab
record_event data_disk_mounted "$(date --iso-8601=seconds)" var-lib-musictotab.mount

wait_nvidia() {
  for attempt in $(seq 1 30); do
    if timeout 5s nvidia-smi >/dev/null 2>&1; then
      record_event nvidia_ready "$(date --iso-8601=seconds)" nvidia-smi
      return 0
    fi
    [ "$attempt" -lt 30 ] || return 1
    sleep 5
  done
}
wait_docker() {
  timeout 30s systemctl start containerd.service
  timeout 30s systemctl start docker.service
  for attempt in $(seq 1 30); do
    if timeout 5s docker info >/dev/null 2>&1; then
      record_event docker_ready "$(date --iso-8601=seconds)" docker.service
      return 0
    fi
    [ "$attempt" -lt 30 ] || return 1
    sleep 5
  done
}
wait_nvidia & nvidia_pid=$!
wait_docker & docker_pid=$!
wait "$nvidia_pid"
wait "$docker_pid"
exec python3 /usr/local/lib/musictotab/gpu_phase2_supervisor.py
SCRIPT
chmod 0750 /usr/local/sbin/musictotab-gpu-start-phase2

cat >/usr/local/sbin/musictotab-gpu-prepare-phase2 <<'SCRIPT'
#!/usr/bin/env bash
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "La preparación requiere root" >&2; exit 1; }

# Phase 1 concentra la única operación remota de mantenimiento: secretos, login y pull por digest.
/usr/local/sbin/musictotab-gpu-prepare-phase1
# shellcheck disable=SC1091
source /etc/musictotab/runtime-phase1.env
prepare_dir="$(mktemp -d /etc/musictotab/.phase2-prepare.XXXXXX)"
cleanup() { rm -rf -- "$prepare_dir"; }
trap cleanup EXIT
umask 077

base_env="$prepare_dir/worker-base.env"
grep -vE '^(MTT_QUEUE_NAME|MTT_WORKER_ID|MTT_WORKER_PREWARM_MODE|MTT_WORKER_PREWARM_INSTRUMENT|MTT_WORKER_ENGINE|MTT_WORKER_ENGINE_CLASS|MTT_DATABASE_WORKER_JOB_FILTER|MTT_MUSCRIPTOR_ENABLED)=' \
  /etc/musictotab/worker-phase1.env >"$base_env"

make_worker_env() {
  local destination="$1" queue="$2" worker_id="$3" mode="$4" engine="$5" engine_class="$6" instrument="${7:-}"
  cp "$base_env" "$destination"
  {
    printf 'MTT_QUEUE_NAME=%s\n' "$queue"
    printf 'MTT_WORKER_ID=%s\n' "$worker_id"
    printf 'MTT_WORKER_PREWARM_MODE=%s\n' "$mode"
    printf 'MTT_WORKER_ENGINE=%s\n' "$engine"
    printf 'MTT_WORKER_ENGINE_CLASS=%s\n' "$engine_class"
    printf 'MTT_DATABASE_WORKER_JOB_FILTER=%s\n' "$([ -z "$instrument" ] && echo "$engine" || echo "$engine:$instrument")"
    printf 'MTT_MUSCRIPTOR_ENABLED=%s\n' "$([ "$engine" = muscriptor ] && echo true || echo false)"
    [ -z "$instrument" ] || printf 'MTT_WORKER_PREWARM_INSTRUMENT=%s\n' "$instrument"
  } >>"$destination"
}

make_worker_env "$prepare_dir/separation.env" mtt:queue:gpu:separation worker-gpu-separation separation separation separation
make_worker_env "$prepare_dir/muscriptor-worker.env" mtt:queue:gpu:muscriptor worker-gpu-muscriptor muscriptor muscriptor muscriptor

timeout 90s systemctl stop musictotab-gpu-phase2.service >/dev/null 2>&1 || true
timeout 90s docker rm -f \
  mtt-worker-separation-prepared \
  mtt-worker-muscriptor-bridge-prepared >/dev/null 2>&1 || true

create_worker() {
  local name="$1" env_file="$2"
  docker create \
    --name "$name" \
    --label com.musictotab.runtime=selective-phase2 \
    --network musictotab \
    --gpus all \
    --env-file "$env_file" \
    --restart no \
    "$MTT_WORKER_IMAGE_REF" >/dev/null
  [ "$(docker container inspect --format '{{.Image}}' "$name")" = "$MTT_WORKER_IMAGE_ID" ]
}
create_worker mtt-worker-separation-prepared "$prepare_dir/separation.env"
create_worker mtt-worker-muscriptor-bridge-prepared "$prepare_dir/muscriptor-worker.env"

{
  printf 'MTT_RUNTIME_VERSION=%q\n' selective-phase2
  printf 'MTT_RUNTIME_PREPARED_AT=%q\n' "$(date --iso-8601=seconds)"
  printf 'MTT_WORKER_IMAGE_ID=%q\n' "$MTT_WORKER_IMAGE_ID"
  printf 'MTT_WORKER_IMAGE_REF=%q\n' "$MTT_WORKER_IMAGE_REF"
  printf 'MTT_MUSCRIPTOR_IMAGE_ID=%q\n' "$MTT_MUSCRIPTOR_IMAGE_ID"
  printf 'MTT_MUSCRIPTOR_CONTAINER=%q\n' "$MTT_MUSCRIPTOR_CONTAINER"
  printf 'MTT_SEPARATION_CONTAINER=%q\n' mtt-worker-separation-prepared
  printf 'MTT_MUSCRIPTOR_WORKER_CONTAINER=%q\n' mtt-worker-muscriptor-bridge-prepared
} >"$prepare_dir/runtime.env"

install -o root -g root -m 0600 "$prepare_dir/runtime.env" /etc/musictotab/runtime-phase2.env
install -o root -g root -m 0600 /etc/musictotab/compute-phase1.env /etc/musictotab/compute-phase2.env
for env_name in separation muscriptor-worker; do
  install -o root -g root -m 0600 "$prepare_dir/$env_name.env" "/etc/musictotab/worker-phase2-$env_name.env"
done
systemctl disable musictotab-gpu-phase1.service >/dev/null 2>&1 || true
systemctl enable musictotab-gpu-phase2.service >/dev/null
echo "Runtime selective-phase2 preparado; no se ha arrancado ningún motor"
SCRIPT
chmod 0750 /usr/local/sbin/musictotab-gpu-prepare-phase2

cat >/usr/local/sbin/musictotab-gpu-rollback-phase1 <<'SCRIPT'
#!/usr/bin/env bash
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "El rollback requiere root" >&2; exit 1; }
systemctl disable --now musictotab-gpu-phase2.service >/dev/null 2>&1 || true
systemctl enable musictotab-gpu-phase1.service >/dev/null
systemctl start musictotab-gpu-phase1.service
echo "Rollback a prepared-phase1 completado"
SCRIPT
chmod 0750 /usr/local/sbin/musictotab-gpu-rollback-phase1

cat >/etc/systemd/system/musictotab-gpu-phase2.service <<'UNIT'
[Unit]
Description=MusicToTab selective GPU runtime supervisor (phase 2)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStart=/usr/local/sbin/musictotab-gpu-start-phase2
ExecStop=-/usr/bin/docker stop -t 15 mtt-worker-separation-prepared mtt-worker-muscriptor-bridge-prepared mtt-muscriptor-prepared
Restart=on-failure
RestartSec=2
TimeoutStartSec=300
TimeoutStopSec=90

[Install]
WantedBy=multi-user.target
UNIT

cat >/usr/local/sbin/musictotab-gpu-start-phase4 <<'SCRIPT'
#!/usr/bin/env bash
set -euo pipefail

log() { logger -t musictotab-gpu-phase4 "$*"; echo "$*"; }
event_buffer=/run/musictotab-boot-events-phase4.tsv
runtime_env=/etc/musictotab/runtime-phase4.env
compute_env=/etc/musictotab/compute-phase4.env
: >"$event_buffer"

require_root_config() {
  local path="$1" metadata
  [ -f "$path" ] || { log "Falta el runtime preparado: $path"; return 1; }
  metadata="$(stat -c '%u:%g:%a' "$path")"
  case "$metadata" in
    0:0:600|0:0:400) ;;
    *) log "Permisos inseguros en $path ($metadata)"; return 1 ;;
  esac
}

require_root_config "$runtime_env"
require_root_config "$compute_env"
# shellcheck disable=SC1090
source "$runtime_env"
# shellcheck disable=SC1090
source "$compute_env"
export MTT_BOOT_COMPUTE_TOKEN MTT_RUNTIME_VERSION MTT_BOOT_EVENT_BUFFER="$event_buffer"
export MTT_WORKER_IMAGE_ID MTT_MUSCRIPTOR_IMAGE_ID
export MTT_SEPARATION_IMAGE_ID MTT_MUSCRIPTOR_WORKER_IMAGE_ID
export MTT_MUSCRIPTOR_CONTAINER MTT_SEPARATION_CONTAINER
export MTT_MUSCRIPTOR_WORKER_CONTAINER

record_event() { printf '%s\t%s\t%s\n' "$1" "$2" "${3:-}" >>"$event_buffer"; }
entered="$(systemctl show walinuxagent.service --property=ActiveEnterTimestamp --value 2>/dev/null || true)"
if [ -n "$entered" ] && [ "$entered" != "n/a" ]; then
  record_event guest_agent_ready "$(date --date="$entered" --iso-8601=seconds)" walinuxagent.service
fi
install -d -m 0750 /var/lib/musictotab
mountpoint -q /var/lib/musictotab || timeout 30s mount /var/lib/musictotab
record_event data_disk_mounted "$(date --iso-8601=seconds)" var-lib-musictotab.mount

wait_nvidia() {
  for attempt in $(seq 1 30); do
    if timeout 5s nvidia-smi >/dev/null 2>&1; then
      record_event nvidia_ready "$(date --iso-8601=seconds)" nvidia-smi
      return 0
    fi
    [ "$attempt" -lt 30 ] || return 1
    sleep 5
  done
}
wait_docker() {
  timeout 30s systemctl start containerd.service
  timeout 30s systemctl start docker.service
  for attempt in $(seq 1 30); do
    if timeout 5s docker info >/dev/null 2>&1; then
      record_event docker_ready "$(date --iso-8601=seconds)" docker.service
      return 0
    fi
    [ "$attempt" -lt 30 ] || return 1
    sleep 5
  done
}
wait_nvidia & nvidia_pid=$!
wait_docker & docker_pid=$!
wait "$nvidia_pid"
wait "$docker_pid"
exec python3 /usr/local/lib/musictotab/gpu_phase2_supervisor.py
SCRIPT
chmod 0750 /usr/local/sbin/musictotab-gpu-start-phase4

cat >/usr/local/sbin/musictotab-gpu-prepare-phase4 <<'SCRIPT'
#!/usr/bin/env bash
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "La preparación requiere root" >&2; exit 1; }

# Conserva íntegramente phase2 como rollback y reutiliza sus secretos y configuración.
/usr/local/sbin/musictotab-gpu-prepare-phase2
# shellcheck disable=SC1091
source /etc/musictotab/runtime-phase2.env
prepare_dir="$(mktemp -d /etc/musictotab/.phase4-prepare.XXXXXX)"
cleanup() { rm -rf -- "$prepare_dir"; }
trap cleanup EXIT
umask 077

acr_token="$(az acr login --name '__ACR_NAME__' --expose-token --query accessToken -o tsv)"
printf '%s' "$acr_token" | docker login '__ACR_SERVER__' \
  --username 00000000-0000-0000-0000-000000000000 --password-stdin >/dev/null
docker pull '__SEPARATION_IMAGE__'
docker pull '__MUSCRIPTOR_WORKER_IMAGE__'
separation_image_id="$(docker image inspect --format '{{.Id}}' '__SEPARATION_IMAGE__')"
muscriptor_worker_image_id="$(docker image inspect --format '{{.Id}}' '__MUSCRIPTOR_WORKER_IMAGE__')"
for image_id in "$separation_image_id" "$muscriptor_worker_image_id"; do
  [[ "$image_id" == sha256:* ]] || { echo "Checksum de imagen phase4 inválido" >&2; exit 1; }
done
docker logout '__ACR_SERVER__' >/dev/null 2>&1 || true
[ ! -f /root/.docker/config.json ] || chmod 0600 /root/.docker/config.json

prepare_env() {
  local source="$1" destination="$2"
  grep -vE '^MTT_WORKER_CAPABILITY_PROBE_ENABLED=' "$source" >"$destination"
  printf 'MTT_WORKER_CAPABILITY_PROBE_ENABLED=false\n' >>"$destination"
}
prepare_env /etc/musictotab/worker-phase2-separation.env "$prepare_dir/separation.env"
prepare_env /etc/musictotab/worker-phase2-muscriptor-worker.env "$prepare_dir/muscriptor-worker.env"

timeout 90s systemctl stop musictotab-gpu-phase4.service >/dev/null 2>&1 || true
timeout 90s docker rm -f \
  mtt-worker-separation-phase4 \
  mtt-worker-muscriptor-bridge-phase4 >/dev/null 2>&1 || true

create_worker() {
  local name="$1" env_file="$2" image_ref="$3" image_id="$4" gpu="$5"
  local args=(create --name "$name" --label com.musictotab.runtime=split-images-phase4 \
    --network musictotab --env-file "$env_file" --restart no)
  [ "$gpu" = true ] && args+=(--gpus all)
  args+=("$image_ref")
  docker "${args[@]}" >/dev/null
  [ "$(docker container inspect --format '{{.Image}}' "$name")" = "$image_id" ]
}
create_worker mtt-worker-separation-phase4 "$prepare_dir/separation.env" \
  '__SEPARATION_IMAGE__' "$separation_image_id" true
create_worker mtt-worker-muscriptor-bridge-phase4 "$prepare_dir/muscriptor-worker.env" \
  '__MUSCRIPTOR_WORKER_IMAGE__' "$muscriptor_worker_image_id" false

{
  printf 'MTT_RUNTIME_VERSION=%q\n' split-images-phase4
  printf 'MTT_RUNTIME_PREPARED_AT=%q\n' "$(date --iso-8601=seconds)"
  # Compatibilidad del supervisor; las comprobaciones efectivas usan los dos IDs específicos.
  printf 'MTT_WORKER_IMAGE_ID=%q\n' "$separation_image_id"
  printf 'MTT_SEPARATION_IMAGE_ID=%q\n' "$separation_image_id"
  printf 'MTT_MUSCRIPTOR_WORKER_IMAGE_ID=%q\n' "$muscriptor_worker_image_id"
  printf 'MTT_MUSCRIPTOR_IMAGE_ID=%q\n' "$MTT_MUSCRIPTOR_IMAGE_ID"
  printf 'MTT_MUSCRIPTOR_CONTAINER=%q\n' "$MTT_MUSCRIPTOR_CONTAINER"
  printf 'MTT_SEPARATION_CONTAINER=%q\n' mtt-worker-separation-phase4
  printf 'MTT_MUSCRIPTOR_WORKER_CONTAINER=%q\n' mtt-worker-muscriptor-bridge-phase4
} >"$prepare_dir/runtime.env"

install -o root -g root -m 0600 "$prepare_dir/runtime.env" /etc/musictotab/runtime-phase4.env
install -o root -g root -m 0600 /etc/musictotab/compute-phase2.env /etc/musictotab/compute-phase4.env
for env_name in separation muscriptor-worker; do
  install -o root -g root -m 0600 "$prepare_dir/$env_name.env" "/etc/musictotab/worker-phase4-$env_name.env"
done
systemctl disable musictotab-gpu-phase1.service musictotab-gpu-phase2.service >/dev/null 2>&1 || true
systemctl enable musictotab-gpu-phase4.service >/dev/null
echo "Runtime split-images-phase4 preparado; no se ha arrancado ningún motor"
SCRIPT
chmod 0750 /usr/local/sbin/musictotab-gpu-prepare-phase4

cat >/usr/local/sbin/musictotab-gpu-rollback-phase2 <<'SCRIPT'
#!/usr/bin/env bash
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "El rollback requiere root" >&2; exit 1; }
systemctl disable --now musictotab-gpu-phase4.service >/dev/null 2>&1 || true
test -f /etc/musictotab/runtime-phase2.env
systemctl enable musictotab-gpu-phase2.service >/dev/null
systemctl start musictotab-gpu-phase2.service
echo "Rollback a selective-phase2 completado"
SCRIPT
chmod 0750 /usr/local/sbin/musictotab-gpu-rollback-phase2

cat >/etc/systemd/system/musictotab-gpu-phase4.service <<'UNIT'
[Unit]
Description=MusicToTab split-image GPU runtime supervisor (phase 4)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStart=/usr/local/sbin/musictotab-gpu-start-phase4
ExecStop=-/usr/bin/docker stop -t 15 mtt-worker-separation-phase4 mtt-worker-muscriptor-bridge-phase4 mtt-muscriptor-prepared
Restart=on-failure
RestartSec=2
TimeoutStartSec=300
TimeoutStopSec=90

[Install]
WantedBy=multi-user.target
UNIT

systemctl daemon-reload
# No se habilita hasta ejecutar correctamente musictotab-gpu-prepare-phase1. Así, una VM recién
# creada nunca anuncia un runtime que aún no tiene secretos, imágenes y contenedores validados.
echo "Host phase1/phase2/phase4 instalado; ejecute /usr/local/sbin/musictotab-gpu-prepare-phase4 durante el despliegue"
