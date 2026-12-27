import pytest
from mtt_core.storage import AzureBlobStorage

pytest.importorskip("aiohttp")
pytest.importorskip("azure.identity.aio")
pytest.importorskip("azure.storage.blob.aio")


async def test_azure_blob_client_uses_account_url_without_access_keys():
    storage = AzureBlobStorage(
        account_url="https://musicdemo.blob.core.windows.net",
        container="mtt-artifacts",
    )
    assert storage.account_name == "musicdemo"
    assert storage.container == "mtt-artifacts"
    await storage.close()
