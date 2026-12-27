"""Renderiza el bootstrap versionado para actualizar una VM ya aprovisionada."""

from __future__ import annotations

import argparse
from pathlib import Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--key-vault-name", required=True)
    parser.add_argument("--web-url", required=True)
    parser.add_argument("--storage-url", required=True)
    parser.add_argument("--function-url", required=True)
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--acr-name", required=True)
    parser.add_argument("--acr-server", required=True)
    parser.add_argument("--muscriptor-image", required=True)
    parser.add_argument("--worker-image", required=True)
    parser.add_argument("--separation-image", required=True)
    parser.add_argument("--muscriptor-worker-image", required=True)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    source = Path(__file__).with_name("gpu-bootstrap.sh").read_text(encoding="utf-8")
    replacements = {
        "__KEY_VAULT_NAME__": args.key_vault_name,
        "__WEB_URL__": args.web_url,
        "__STORAGE_URL__": args.storage_url,
        "__FUNCTION_URL__": args.function_url,
        "__API_URL__": args.api_url,
        "__ACR_NAME__": args.acr_name,
        "__ACR_SERVER__": args.acr_server,
        "__MUSCRIPTOR_IMAGE__": args.muscriptor_image,
        "__WORKER_IMAGE__": args.worker_image,
        "__SEPARATION_IMAGE__": args.separation_image,
        "__MUSCRIPTOR_WORKER_IMAGE__": args.muscriptor_worker_image,
    }
    rendered = source
    for placeholder, value in replacements.items():
        rendered = rendered.replace(placeholder, value)
    unresolved = sorted(token for token in replacements if token in rendered)
    if unresolved:
        raise RuntimeError(f"Placeholders sin resolver: {', '.join(unresolved)}")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(rendered, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
