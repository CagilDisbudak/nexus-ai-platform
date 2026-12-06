"""`S3ObjectStore` against a real S3-compatible server (SeaweedFS, as in Compose)."""

from __future__ import annotations

import os
import time
from collections.abc import Iterator

import pytest

from nexus_knowledge.storage import ObjectStoreError, S3ObjectStore

SEAWEEDFS_IMAGE = "chrislusf/seaweedfs:4.56"
ACCESS_KEY = "nexus-test-access"
SECRET_KEY = "nexus-test-secret-key-0123456789"
# Same start-up command as compose.yaml: the identity file is generated from environment variables.
COMMAND = (
    'umask 077; printf \'{"identities":[{"name":"nexus","credentials":[{"accessKey":"%s","secretKey":"%s"}],'
    '"actions":["Admin","Read","List","Tagging","Write"]}]}\' "$S3_ACCESS_KEY" "$S3_SECRET_KEY" > /tmp/s3.json '
    "&& exec weed server -dir=/data -s3 -s3.port=8333 -s3.config=/tmp/s3.json -volume.max=0 "
    "-master.volumeSizeLimitMB=64 -master.telemetry=false"
)


@pytest.fixture(scope="module")
def endpoint() -> Iterator[str]:
    configured = os.environ.get("NEXUS_KNOWLEDGE_TEST_S3_ENDPOINT")
    if configured:
        yield configured
        return
    from testcontainers.core.container import DockerContainer

    container = (
        DockerContainer(SEAWEEDFS_IMAGE)
        .with_env("S3_ACCESS_KEY", ACCESS_KEY)
        .with_env("S3_SECRET_KEY", SECRET_KEY)
        .with_kwargs(entrypoint=["/bin/sh", "-c"])
        .with_command([COMMAND])
        .with_exposed_ports(8333)
    )
    container.start()
    try:
        url = f"http://{container.get_container_host_ip()}:{container.get_exposed_port(8333)}"
        store = S3ObjectStore(
            bucket="probe",
            endpoint_url=url,
            region="us-east-1",
            access_key=ACCESS_KEY,
            secret_key=SECRET_KEY,
        )
        deadline = time.monotonic() + 240
        while True:
            try:
                store.ensure_ready()
                break
            except ObjectStoreError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(1)
        yield url
    finally:
        container.stop()


def test_round_trip_prefix_delete_and_authentication(endpoint: str) -> None:
    store = S3ObjectStore(
        bucket="nexus-knowledge",
        endpoint_url=endpoint,
        region="us-east-1",
        access_key=ACCESS_KEY,
        secret_key=SECRET_KEY,
    )
    store.ensure_ready()  # creates the bucket
    store.ensure_ready()  # idempotent
    store.put("org/a/ws/b/kb/c/doc/d/v1/hash", b"first", "text/plain")
    store.put("org/a/ws/b/kb/c/doc/d/v2/hash", b"second", "text/plain")
    store.put("org/z/ws/b/kb/c/doc/d/v1/hash", b"other tenant", "text/plain")
    assert store.get("org/a/ws/b/kb/c/doc/d/v2/hash") == b"second"
    assert store.delete_prefix("org/a/ws/b/kb/c/doc/d/") == 2
    with pytest.raises(ObjectStoreError):
        store.get("org/a/ws/b/kb/c/doc/d/v1/hash")
    assert store.get("org/z/ws/b/kb/c/doc/d/v1/hash") == b"other tenant"
    intruder = S3ObjectStore(
        bucket="nexus-knowledge",
        endpoint_url=endpoint,
        region="us-east-1",
        access_key=ACCESS_KEY,
        secret_key="wrong-secret",
    )
    with pytest.raises(ObjectStoreError):
        intruder.get("org/z/ws/b/kb/c/doc/d/v1/hash")
    with pytest.raises(ValueError, match="Invalid object key"):
        store.put("../escape", b"x", "text/plain")
