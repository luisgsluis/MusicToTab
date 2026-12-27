from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BOOTSTRAP = ROOT / "infrastructure" / "azure" / "gpu-bootstrap.sh"


def _heredoc(source: str, destination: str, marker: str = "SCRIPT") -> str:
    opener = f"cat >{destination} <<'{marker}'\n"
    start = source.index(opener) + len(opener)
    end = source.index(f"\n{marker}\n", start)
    return source[start:end]


def test_phase2_boot_selects_prepared_runtime_without_remote_maintenance() -> None:
    source = BOOTSTRAP.read_text(encoding="utf-8")
    start = _heredoc(source, "/usr/local/sbin/musictotab-gpu-start-phase2")
    supervisor = _heredoc(
        source,
        "/usr/local/lib/musictotab/gpu_phase2_supervisor.py",
        marker="PYTHON",
    )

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
    assert not any(command in supervisor for command in forbidden)
    assert "/v1/system/compute-demand" in supervisor
    assert 'demand.get("required_engine")' in supervisor
    assert 'demand.get("required_instrument")' not in supervisor
    assert "WORKERS[selected[0]]" in supervisor


def test_phase2_prepares_separate_workers_and_never_starts_them() -> None:
    source = BOOTSTRAP.read_text(encoding="utf-8")
    prepare = _heredoc(source, "/usr/local/sbin/musictotab-gpu-prepare-phase2")

    assert "/usr/local/sbin/musictotab-gpu-prepare-phase1" in prepare
    assert "mtt:queue:gpu:separation" in prepare
    assert "mtt:queue:gpu:muscriptor" in prepare
    assert "basic_pitch" not in prepare
    assert "docker create" in prepare
    assert "docker start" not in prepare
    assert "selective-phase2" in prepare
    assert "MTT_DATABASE_WORKER_JOB_FILTER" in prepare
    assert "-m 0600" in prepare


def test_phase2_has_safe_unit_and_phase1_rollback() -> None:
    source = BOOTSTRAP.read_text(encoding="utf-8")

    assert "musictotab-gpu-phase2.service" in source
    assert "Type=simple" in source
    assert "Restart=on-failure" in source
    assert "musictotab-gpu-rollback-phase1" in source
    assert "systemctl disable --now musictotab-gpu-phase2.service" in source
    assert "systemctl enable musictotab-gpu-phase1.service" in source
    assert (
        "RequiresMountsFor=/var/lib/musictotab"
        not in source.split("cat >/etc/systemd/system/musictotab-gpu-phase2.service <<'UNIT'", 1)[
            1
        ].split("\nUNIT\n", 1)[0]
    )
