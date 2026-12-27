from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_bicep_supports_generalized_gallery_image_without_custom_data() -> None:
    main = (ROOT / "infrastructure/azure/main.bicep").read_text(encoding="utf-8")
    resources = (ROOT / "infrastructure/azure/resources.bicep").read_text(encoding="utf-8")

    assert "param gpuImageId string = ''" in main
    assert "gpuImageId: gpuImageId" in main
    assert "var usePreparedGpuImage = !empty(gpuImageId)" in resources
    assert "...(!usePreparedGpuImage ?" in resources
    assert "customData: base64(bootstrapFinal)" in resources
    assert "imageReference: usePreparedGpuImage ?" in resources
    assert "id: gpuImageId" in resources
    assert "storageAccountType: 'Premium_LRS'" in resources


def test_bootstrap_persists_runtime_outside_ephemeral_mnt() -> None:
    bootstrap = (ROOT / "infrastructure/azure/gpu-bootstrap.sh").read_text(encoding="utf-8")

    assert "/mnt/musictotab" not in bootstrap
    assert "mnt-musictotab.mount" not in bootstrap
    assert "var-lib-musictotab.mount" in bootstrap
    assert 'config["data-root"] = "/var/lib/musictotab/docker"' in bootstrap
    assert 'root = "/var/lib/musictotab/containerd"' in bootstrap
    assert "/var/lib/musictotab/hf-cache" in bootstrap
