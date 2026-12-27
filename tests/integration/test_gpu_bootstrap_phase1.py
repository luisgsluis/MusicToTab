from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BOOTSTRAP = ROOT / "infrastructure" / "azure" / "gpu-bootstrap.sh"


def _heredoc(source: str, destination: str) -> str:
    marker = f"cat >{destination} <<'SCRIPT'\n"
    start = source.index(marker) + len(marker)
    end = source.index("\nSCRIPT\n", start)
    return source[start:end]


def test_normal_boot_only_uses_prepared_runtime() -> None:
    source = BOOTSTRAP.read_text(encoding="utf-8")
    start_script = _heredoc(source, "/usr/local/sbin/musictotab-gpu-start-phase1")

    forbidden = (
        "az login",
        "keyvault secret",
        "az acr login",
        "docker login",
        "docker pull",
        "docker run",
        "docker rm",
    )
    assert all(command not in start_script for command in forbidden)
    assert 'docker start "$MTT_MUSCRIPTOR_CONTAINER" "$MTT_WORKER_CONTAINER"' in start_script
    assert "verify_container" in start_script
    assert "wait_nvidia &" in start_script
    assert "wait_docker &" in start_script


def test_deployment_prepares_immutable_containers_and_root_only_config() -> None:
    source = BOOTSTRAP.read_text(encoding="utf-8")
    prepare_script = _heredoc(source, "/usr/local/sbin/musictotab-gpu-prepare-phase1")

    assert "az login --identity" in prepare_script
    assert prepare_script.count("az keyvault secret show") == 1
    assert "docker pull '__MUSCRIPTOR_IMAGE__'" in prepare_script
    assert "docker pull '__WORKER_IMAGE__'" in prepare_script
    assert prepare_script.count("docker create") == 2
    assert "--restart no" in prepare_script
    assert "install -o root -g root -m 0600" in prepare_script
    assert "MTT_MUSCRIPTOR_IMAGE_ID" in prepare_script
    assert "MTT_WORKER_IMAGE_ID" in prepare_script
    assert "systemctl enable musictotab-gpu-phase1.service" in prepare_script


def test_phase1_is_not_enabled_before_successful_preparation() -> None:
    source = BOOTSTRAP.read_text(encoding="utf-8")
    tail = source.rsplit("SCRIPT\n", 1)[-1]

    assert "systemctl enable musictotab-gpu-phase1.service" not in tail
    assert "No se habilita hasta ejecutar correctamente" in tail
    assert "/usr/local/sbin/musictotab-gpu-rollback-phase0" in source
    phase1_unit = source.split(
        "cat >/etc/systemd/system/musictotab-gpu-phase1.service <<'UNIT'", 1
    )[1].split("\nUNIT\n", 1)[0]
    assert "RequiresMountsFor=/var/lib/musictotab" not in phase1_unit


def test_azure_agent_goal_state_period_is_normalized() -> None:
    source = BOOTSTRAP.read_text(encoding="utf-8")

    assert "Extensions.GoalStatePeriod=6" in source
    assert "timeout 60s systemctl restart containerd docker" in source
