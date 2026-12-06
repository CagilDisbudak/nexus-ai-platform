"""Object storage for uploaded originals (ADR-0018).

`S3ObjectStore` speaks the S3 API (SeaweedFS in the default Compose environment, AWS S3 or any compatible
service elsewhere). `FileObjectStore` keeps objects on local disk for development and tests. Keys never
contain user-supplied names: `org/<id>/ws/<id>/kb/<id>/doc/<id>/v<n>/<sha256>`.
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Any, Protocol

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from nexus_knowledge.config import Settings

_KEY = re.compile(r"^[a-z0-9/_.-]{1,500}$")


class ObjectStoreError(RuntimeError):
    """The object store is unreachable or rejected the operation (retryable)."""


class ObjectStore(Protocol):
    def ensure_ready(self) -> None: ...
    def put(self, key: str, data: bytes, content_type: str) -> None: ...
    def get(self, key: str) -> bytes: ...
    def delete_prefix(self, prefix: str) -> int: ...


def version_key(
    organization_id: uuid.UUID,
    workspace_id: uuid.UUID,
    knowledge_base_id: uuid.UUID,
    document_id: uuid.UUID,
    version_number: int,
    content_hash: str,
) -> str:
    return (
        f"{document_prefix(organization_id, workspace_id, knowledge_base_id, document_id)}"
        f"v{version_number}/{content_hash}"
    )


def document_prefix(
    organization_id: uuid.UUID,
    workspace_id: uuid.UUID,
    knowledge_base_id: uuid.UUID,
    document_id: uuid.UUID,
) -> str:
    return f"org/{organization_id}/ws/{workspace_id}/kb/{knowledge_base_id}/doc/{document_id}/"


def repository_prefix(
    organization_id: uuid.UUID, workspace_id: uuid.UUID, repository_id: uuid.UUID
) -> str:
    return f"org/{organization_id}/ws/{workspace_id}/repo/{repository_id}/"


def snapshot_key(
    organization_id: uuid.UUID, workspace_id: uuid.UUID, repository_id: uuid.UUID, content_hash: str
) -> str:
    """Snapshots are content-addressed per repository, so identical snapshots are stored once."""
    return f"{repository_prefix(organization_id, workspace_id, repository_id)}snapshots/{content_hash}.tar.gz"


def upload_prefix(
    organization_id: uuid.UUID,
    workspace_id: uuid.UUID,
    repository_id: uuid.UUID,
    version_id: uuid.UUID,
) -> str:
    return f"{repository_prefix(organization_id, workspace_id, repository_id)}uploads/{version_id}/"


def _check_key(key: str) -> str:
    if not _KEY.match(key) or ".." in key or key.startswith("/"):
        raise ValueError(f"Invalid object key: {key!r}")
    return key


class S3ObjectStore:
    def __init__(
        self,
        *,
        bucket: str,
        endpoint_url: str | None,
        region: str,
        access_key: str,
        secret_key: str,
    ) -> None:
        self._bucket = bucket
        self._client: Any = boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            region_name=region,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            config=Config(
                s3={"addressing_style": "path"},
                retries={"max_attempts": 3, "mode": "standard"},
                connect_timeout=5,
                read_timeout=60,
                # Only send checksums the server requires; some S3-compatible servers reject the newer defaults.
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
            ),
        )

    def ensure_ready(self) -> None:
        try:
            self._client.head_bucket(Bucket=self._bucket)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") not in {"404", "NoSuchBucket", "NotFound"}:
                raise ObjectStoreError(f"Object store check failed: {exc}") from exc
            try:
                self._client.create_bucket(Bucket=self._bucket)
            except ClientError as create_exc:
                raise ObjectStoreError(f"Cannot create bucket: {create_exc}") from create_exc
        except Exception as exc:
            raise ObjectStoreError(f"Object store unreachable: {type(exc).__name__}") from exc

    def put(self, key: str, data: bytes, content_type: str) -> None:
        key = _check_key(key)  # invalid keys are programming errors, not retryable outages
        try:
            self._client.put_object(
                Bucket=self._bucket, Key=key, Body=data, ContentType=content_type
            )
        except Exception as exc:
            raise ObjectStoreError(f"Upload to object store failed: {type(exc).__name__}") from exc

    def get(self, key: str) -> bytes:
        key = _check_key(key)
        try:
            response = self._client.get_object(Bucket=self._bucket, Key=key)
            body: bytes = response["Body"].read()
        except Exception as exc:
            raise ObjectStoreError(
                f"Download from object store failed: {type(exc).__name__}"
            ) from exc
        return body

    def delete_prefix(self, prefix: str) -> int:
        _check_key(prefix)
        deleted = 0
        try:
            paginator = self._client.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self._bucket, Prefix=prefix):
                keys = [{"Key": item["Key"]} for item in page.get("Contents", [])]
                for item in keys:
                    self._client.delete_object(Bucket=self._bucket, Key=item["Key"])
                deleted += len(keys)
        except Exception as exc:
            raise ObjectStoreError(f"Object store deletion failed: {type(exc).__name__}") from exc
        return deleted


class FileObjectStore:
    """Local-disk object store for development and tests (rejected in production by configuration)."""

    def __init__(self, root: str) -> None:
        self._root = Path(root).resolve()

    def _path(self, key: str) -> Path:
        path = (self._root / _check_key(key)).resolve()
        if not path.is_relative_to(self._root):
            raise ValueError(f"Invalid object key: {key!r}")
        return path

    def ensure_ready(self) -> None:
        self._root.mkdir(parents=True, exist_ok=True)

    def put(self, key: str, data: bytes, content_type: str) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def get(self, key: str) -> bytes:
        try:
            return self._path(key).read_bytes()
        except FileNotFoundError as exc:
            raise ObjectStoreError(f"Object not found: {key}") from exc

    def delete_prefix(self, prefix: str) -> int:
        base = self._path(prefix.rstrip("/"))
        if not base.exists():
            return 0
        files = [p for p in base.rglob("*") if p.is_file()]
        for file in files:
            file.unlink()
        for directory in sorted((p for p in base.rglob("*") if p.is_dir()), reverse=True):
            directory.rmdir()
        base.rmdir()
        return len(files)


def build_object_store(settings: Settings) -> ObjectStore:
    if settings.object_store == "filesystem":
        return FileObjectStore(settings.filesystem_root)
    return S3ObjectStore(
        bucket=settings.s3_bucket,
        endpoint_url=settings.s3_endpoint_url,
        region=settings.s3_region,
        access_key=settings.s3_access_key.get_secret_value() if settings.s3_access_key else "",
        secret_key=settings.s3_secret_key.get_secret_value() if settings.s3_secret_key else "",
    )
