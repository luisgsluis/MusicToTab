from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BOOTSTRAP = ROOT / "infrastructure" / "azure" / "gpu-bootstrap.sh"


def _heredoc(source: str, destination: str, marker: str = "SCRIPT") -> str:
    opener = f"cat >{destination} <<'{marker}'\n"
    start = source.index(opener) + len(opener)
    end = source.index(f"\n{marker}\n", start)
    return source[start:end]


def test_phase4_normal_boot_has_no_remote_maintenance() -> None:
    source = BOOTSTRAP.read_text(encoding="utf-8")
    start = _heredoc(source, "/usr/local/sbin/musictotab-gpu-start-phase4")

    forbidden = (
        "az login",
        "keyvault secret",
        "az acr login",
        "docker login",
        "docker pull",
        "docker run",
        "docker rm",
    )
    assert not any(command in start for command in forbidden)
    assert "runtime-phase4.env" in start
    assert "MTT_SEPARATION_IMAGE_ID" in start
    assert "gpu_phase2_supervisor.py" in start


def test_phase4_prepares_engine_specific_images_without_starting_them() -> None:
    source = BOOTSTRAP.read_text(encoding="utf-8")
    prepare = _heredoc(source, "/usr/local/sbin/musictotab-gpu-prepare-phase4")

    assert "/usr/local/sbin/musictotab-gpu-prepare-phase2" in prepare
    assert "docker pull '__SEPARATION_IMAGE__'" in prepare
    assert "docker pull '__MUSCRIPTOR_WORKER_IMAGE__'" in prepare
    assert "BASIC_PITCH" not in prepare
    assert prepare.count("create_worker mtt-worker-") == 2
    assert "mtt-worker-muscriptor-bridge-phase4" in prepare
    assert "docker start" not in prepare
    assert "split-images-phase4" in prepare
    assert "MTT_WORKER_CAPABILITY_PROBE_ENABLED=false" in prepare
    assert "-m 0600" in prepare


def test_phase4_checks_each_image_and_has_phase2_rollback() -> None:
    source = BOOTSTRAP.read_text(encoding="utf-8")
    assert "large" not in source.lower()
    supervisor = _heredoc(
        source,
        "/usr/local/lib/musictotab/gpu_phase2_supervisor.py",
        marker="PYTHON",
    )

    assert "WORKER_IMAGE_IDS" in supervisor
    assert 'MUSCRIPTOR = os.environ["MTT_MUSCRIPTOR_CONTAINER"]' in supervisor
    assert '"muscriptor": os.environ["MTT_MUSCRIPTOR_WORKER_CONTAINER"]' in supervisor
    assert 'demand.get("required_model")' not in supervisor
    assert "verify(worker, WORKER_IMAGE_IDS[key])" in supervisor
    assert "musictotab-gpu-rollback-phase2" in source
    assert "systemctl disable --now musictotab-gpu-phase4.service" in source
    assert "systemctl enable musictotab-gpu-phase2.service" in source
    assert (
        "Type=simple"
        in source.split("cat >/etc/systemd/system/musictotab-gpu-phase4.service <<'UNIT'", 1)[
            1
        ].split("\nUNIT\n", 1)[0]
    )
