"""Reads agent submissions (JSON blobs) from an Azure Blob Storage container."""
import json

from azure.core.exceptions import AzureError, ResourceExistsError, ResourceNotFoundError
from azure.storage.blob import ContainerClient, ContentSettings

from app.core.config import Settings


class NotConfigured(Exception):
    pass


class StorageError(Exception):
    pass


def _container(s: Settings) -> ContainerClient:
    if not s.submissions_container:
        raise NotConfigured("SUBMISSIONS_CONTAINER is not set")
    if s.azure_storage_connection_string:
        return ContainerClient.from_connection_string(s.azure_storage_connection_string, s.submissions_container)
    if s.azure_storage_account_url:
        return ContainerClient(s.azure_storage_account_url, s.submissions_container,
                               credential=s.azure_storage_credential or None)
    raise NotConfigured("Set AZURE_STORAGE_CONNECTION_STRING or AZURE_STORAGE_ACCOUNT_URL")


def list_submissions(s: Settings) -> list[dict]:
    try:
        client = _container(s)
        items = [
            {
                "id": b.name,
                "name": b.name.removeprefix(s.submissions_prefix).lstrip("/") or b.name,
                "size": b.size,
                "lastModified": b.last_modified.isoformat() if b.last_modified else None,
            }
            for b in client.list_blobs(name_starts_with=s.submissions_prefix or None)
            if b.name.lower().endswith(".json")
        ]
    except (NotConfigured, StorageError):
        raise
    except AzureError as e:
        raise StorageError(str(e)) from e
    items.sort(key=lambda i: i["lastModified"] or "", reverse=True)
    return items


def get_submission(s: Settings, blob_name: str):
    """Returns (parsed_json_or_None, raw_text). None when the blob is not found."""
    try:
        data = _container(s).download_blob(blob_name).readall()
    except ResourceNotFoundError:
        return None
    except NotConfigured:
        raise
    except AzureError as e:
        raise StorageError(str(e)) from e
    text = data.decode("utf-8-sig", errors="replace")
    try:
        return {"id": blob_name, "content": json.loads(text), "valid": True}
    except ValueError:
        return {"id": blob_name, "content": text, "valid": False}


class AlreadyExists(Exception):
    pass


def upload_submission(s: Settings, filename: str, data: bytes, program: str | None = None) -> dict:
    """Stores a JSON file as a new blob. Never overwrites an existing submission."""
    blob_name = (s.submissions_prefix.rstrip("/") + "/" if s.submissions_prefix else "") + filename
    metadata = {"program": program} if program else None
    try:
        client = _container(s)
        client.upload_blob(blob_name, data, overwrite=False, metadata=metadata,
                           content_settings=ContentSettings(content_type="application/json"))
        props = client.get_blob_client(blob_name).get_blob_properties()
    except NotConfigured:
        raise
    except ResourceExistsError as e:
        raise AlreadyExists(filename) from e
    except AzureError as e:
        raise StorageError(str(e)) from e
    return {
        "id": blob_name,
        "name": filename,
        "size": props.size,
        "lastModified": props.last_modified.isoformat() if props.last_modified else None,
    }
