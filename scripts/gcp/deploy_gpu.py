"""Despliegue idempotente del runtime GPU serverless de MusicToTab en Google Cloud."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[2]
STATE_PATH = WORKSPACE / ".gcp-deployment.json"
GCLOUD_SDK = Path(os.environ["LOCALAPPDATA"]) / "Google" / "Cloud SDK" / "google-cloud-sdk"
GCLOUD = [
    str(GCLOUD_SDK / "platform" / "bundledpython" / "python.exe"),
    str(GCLOUD_SDK / "lib" / "gcloud.py"),
]


def run_gcloud(*arguments: str, capture: bool = False, check: bool = True) -> str:
    result = subprocess.run(
        [*GCLOUD, *map(str, arguments)],
        cwd=WORKSPACE,
        check=False,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )
    if check and result.returncode:
        message = (result.stderr or result.stdout or "gcloud failed").strip()
        raise RuntimeError(f"gcloud {' '.join(arguments)}: {message}")
    return (result.stdout or "").strip()


def exists(*arguments: str) -> bool:
    return subprocess.run(
        [*GCLOUD, *map(str, arguments)],
        cwd=WORKSPACE,
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ).returncode == 0


def validate(args: argparse.Namespace) -> None:
    account = run_gcloud(
        "auth", "list", "--filter=status:ACTIVE", "--format=value(account)", capture=True
    )
    if not account:
        raise RuntimeError("No hay una sesión activa de gcloud")
    project = run_gcloud(
        "projects", "describe", args.project_id, "--format=value(projectId)", capture=True
    )
    billing = run_gcloud(
        "billing",
        "projects",
        "describe",
        args.project_id,
        "--format=value(billingEnabled)",
        capture=True,
    )
    if project != args.project_id or billing.lower() != "true":
        raise RuntimeError("El proyecto no está activo o no tiene facturación")
    print(f"Contexto válido: {account} / {args.project_id} / {args.region}", flush=True)


def add_secret_version(project_id: str, name: str, path: Path) -> None:
    if not exists("secrets", "describe", name, "--project", project_id):
        run_gcloud(
            "secrets",
            "create",
            name,
            "--project",
            project_id,
            "--replication-policy=automatic",
        )
    run_gcloud(
        "secrets", "versions", "add", name, "--project", project_id, f"--data-file={path}"
    )


def bootstrap(args: argparse.Namespace) -> None:
    run_gcloud(
        "services",
        "enable",
        "run.googleapis.com",
        "artifactregistry.googleapis.com",
        "cloudbuild.googleapis.com",
        "secretmanager.googleapis.com",
        "iam.googleapis.com",
        "iamcredentials.googleapis.com",
        "serviceusage.googleapis.com",
        "logging.googleapis.com",
        "monitoring.googleapis.com",
        "--project",
        args.project_id,
    )
    if not exists(
        "artifacts",
        "repositories",
        "describe",
        args.repository,
        "--location",
        args.region,
        "--project",
        args.project_id,
    ):
        run_gcloud(
            "artifacts",
            "repositories",
            "create",
            args.repository,
            "--repository-format=docker",
            "--location",
            args.region,
            "--description=MusicToTab GPU images",
            "--project",
            args.project_id,
        )

    runtime_account = f"mtt-cloudrun-gpu@{args.project_id}.iam.gserviceaccount.com"
    if not exists(
        "iam", "service-accounts", "describe", runtime_account, "--project", args.project_id
    ):
        run_gcloud(
            "iam",
            "service-accounts",
            "create",
            "mtt-cloudrun-gpu",
            "--display-name=MusicToTab Cloud Run GPU",
            "--project",
            args.project_id,
        )

    if not exists("secrets", "describe", "mtt-remote-gpu-token", "--project", args.project_id):
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False) as temporary:
            temporary.write(secrets.token_urlsafe(48))
            temporary_path = Path(temporary.name)
        try:
            add_secret_version(args.project_id, "mtt-remote-gpu-token", temporary_path)
        finally:
            temporary_path.unlink(missing_ok=True)

    hf_exists = exists(
        "secrets", "describe", "mtt-huggingface-token", "--project", args.project_id
    )
    if args.provision_hugging_face_secret and not hf_exists:
        token_path = Path(args.hugging_face_token_file)
        if not token_path.is_file():
            raise RuntimeError(f"No existe el token local de Hugging Face: {token_path}")
        add_secret_version(args.project_id, "mtt-huggingface-token", token_path)
        hf_exists = True
    elif not hf_exists:
        print(
            "AVISO: MuScriptor pendiente; falta autorizar --provision-hugging-face-secret.",
            flush=True,
        )

    build_account = run_gcloud(
        "builds", "get-default-service-account", "--project", args.project_id, capture=True
    )
    bindings = [("mtt-remote-gpu-token", runtime_account)]
    if hf_exists:
        bindings.append(("mtt-huggingface-token", build_account))
    for secret_name, account in bindings:
        run_gcloud(
            "secrets",
            "add-iam-policy-binding",
            secret_name,
            "--member",
            f"serviceAccount:{account}",
            "--role=roles/secretmanager.secretAccessor",
            "--project",
            args.project_id,
            "--quiet",
        )
    run_gcloud(
        "projects",
        "add-iam-policy-binding",
        args.project_id,
        "--member",
        f"serviceAccount:{build_account}",
        "--role=roles/artifactregistry.writer",
        "--condition=None",
        "--quiet",
    )
    print("Bootstrap de Google Cloud completado.", flush=True)


def load_state(args: argparse.Namespace) -> dict[str, str]:
    if STATE_PATH.is_file():
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if state.get("project_id") != args.project_id or state.get("region") != args.region:
            raise RuntimeError("El estado existente pertenece a otro proyecto o región")
        return state
    return {
        "project_id": args.project_id,
        "region": args.region,
        "repository": args.repository,
    }


def save_state(state: dict[str, str]) -> None:
    STATE_PATH.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def build_separation(args: argparse.Namespace) -> None:
    base = f"{args.region}-docker.pkg.dev/{args.project_id}/{args.repository}"
    separation_image = f"{base}/separation:{args.release_tag}"
    cache_image = f"{base}/separation:build-cache"
    run_gcloud(
        "builds",
        "submit",
        ".",
        "--project",
        args.project_id,
        "--region",
        args.region,
        "--ignore-file=.gcloudignore-gpu",
        "--config=infrastructure/gcp/cloudbuild-separation.yaml",
        f"--substitutions=_IMAGE={separation_image},_CACHE_IMAGE={cache_image}",
    )
    state = load_state(args)
    state.update(release_tag=args.release_tag, separation_image=separation_image)
    save_state(state)
    print(f"Imagen de separación publicada: {separation_image}", flush=True)


def build_muscriptor(args: argparse.Namespace) -> None:
    if not exists(
        "secrets", "describe", "mtt-huggingface-token", "--project", args.project_id
    ):
        raise RuntimeError("Falta mtt-huggingface-token; ejecuta Bootstrap con autorización")
    base = f"{args.region}-docker.pkg.dev/{args.project_id}/{args.repository}"
    muscriptor_image = f"{base}/muscriptor-medium:{args.release_tag}"
    cache_image = f"{base}/muscriptor-medium:build-cache"
    run_gcloud(
        "builds",
        "submit",
        ".",
        "--project",
        args.project_id,
        "--region",
        args.region,
        "--ignore-file=.gcloudignore-gpu",
        "--config=infrastructure/gcp/cloudbuild-muscriptor.yaml",
        f"--substitutions=_IMAGE={muscriptor_image},_CACHE_IMAGE={cache_image}",
    )
    state = load_state(args)
    state.update(
        release_tag=args.release_tag,
        muscriptor_image=muscriptor_image,
        muscriptor_medium_image=muscriptor_image,
    )
    save_state(state)
    print(f"Imagen MuScriptor medium publicada: {muscriptor_image}", flush=True)


def build(args: argparse.Namespace) -> None:
    build_separation(args)
    build_muscriptor(args)


def deploy(args: argparse.Namespace) -> None:
    if not STATE_PATH.is_file():
        raise RuntimeError("Falta .gcp-deployment.json; ejecuta primero Build")
    state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    if state["project_id"] != args.project_id or state["region"] != args.region:
        raise RuntimeError("El build no corresponde al proyecto/región solicitados")
    medium_image = state.get("muscriptor_medium_image") or state.get("muscriptor_image")
    if not medium_image:
        raise RuntimeError("Falta la imagen medium; ejecuta BuildMuscriptor")
    gpu_resources = {
        "nvidia-rtx-pro-6000": ("20", "80Gi"),
        "nvidia-l4": ("4", "16Gi"),
    }
    cpu, memory = gpu_resources[args.gpu_type]
    runtime_account = f"mtt-cloudrun-gpu@{args.project_id}.iam.gserviceaccount.com"
    common = [
        "--project",
        args.project_id,
        "--region",
        args.region,
        "--platform=managed",
        "--service-account",
        runtime_account,
        "--gpu=1",
        f"--gpu-type={args.gpu_type}",
        "--no-gpu-zonal-redundancy",
        f"--cpu={cpu}",
        f"--memory={memory}",
        "--concurrency=1",
        "--min-instances=0",
        "--max-instances=1",
        "--timeout=3600",
        "--no-cpu-throttling",
        "--execution-environment=gen2",
        "--port=8080",
        "--set-secrets=MTT_REMOTE_GPU_TOKEN=mtt-remote-gpu-token:latest",
        "--allow-unauthenticated",
        "--quiet",
    ]
    run_gcloud(
        "run", "deploy", "mtt-separation-gpu", "--image", state["separation_image"], *common
    )
    run_gcloud(
        "run",
        "deploy",
        "mtt-muscriptor-medium",
        "--image",
        medium_image,
        (
            "--startup-probe=initialDelaySeconds=0,timeoutSeconds=3,"
            "periodSeconds=3,failureThreshold=300,httpGet.port=8080,httpGet.path=/health"
        ),
        *common,
    )
    state["separation_url"] = run_gcloud(
        "run",
        "services",
        "describe",
        "mtt-separation-gpu",
        "--project",
        args.project_id,
        "--region",
        args.region,
        "--format=value(status.url)",
        capture=True,
    )
    state["muscriptor_url"] = run_gcloud(
        "run",
        "services",
        "describe",
        "mtt-muscriptor-medium",
        "--project",
        args.project_id,
        "--region",
        args.region,
        "--format=value(status.url)",
        capture=True,
    )
    state["muscriptor_medium_url"] = state["muscriptor_url"]
    state["gpu_type"] = args.gpu_type
    state["gpu_cpu"] = cpu
    state["gpu_memory"] = memory
    STATE_PATH.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    print(f"Separación: {state['separation_url']}", flush=True)
    print(f"MuScriptor medium: {state['muscriptor_medium_url']}", flush=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--mode",
        choices=(
            "Validate",
            "Bootstrap",
            "BuildSeparation",
            "BuildMuscriptor",
            "Build",
            "Deploy",
            "All",
        ),
    )
    parser.add_argument("--project-id", required=True)
    parser.add_argument("--region", default="europe-west4")
    parser.add_argument("--repository", default="musictotab")
    parser.add_argument(
        "--gpu-type",
        choices=("nvidia-rtx-pro-6000", "nvidia-l4"),
        default="nvidia-rtx-pro-6000",
    )
    parser.add_argument("--release-tag", required=True)
    parser.add_argument("--hugging-face-token-file", required=True)
    parser.add_argument("--provision-hugging-face-secret", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    validate(args)
    if args.mode in {"Bootstrap", "All"}:
        bootstrap(args)
    if args.mode == "BuildSeparation":
        build_separation(args)
    if args.mode == "BuildMuscriptor":
        build_muscriptor(args)
    if args.mode in {"Build", "All"}:
        build(args)
    if args.mode in {"Deploy", "All"}:
        deploy(args)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001 - CLI con un único error estable
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
