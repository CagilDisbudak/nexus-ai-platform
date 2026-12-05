"""Signing-key management (generation, rotation, failure modes) and operational commands."""

from __future__ import annotations

import stat
from datetime import timedelta
from io import StringIO
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.utils import timezone

from nexus_control.accounts import keys
from nexus_control.accounts.models import AuthSession
from nexus_control.config import get_settings
from nexus_control.iam.models import Permission


@pytest.fixture
def fresh_key_ring(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Run key-ring code against a modified configuration without leaking the cache to other tests."""
    keys.get_key_ring.cache_clear()

    def configure(**changes: Any) -> None:
        config = get_settings().model_copy(update=changes)
        monkeypatch.setattr(keys, "get_settings", lambda: config)
        keys.get_key_ring.cache_clear()

    yield configure
    keys.get_key_ring.cache_clear()


def _write_rsa(path: Path) -> rsa.RSAPrivateKey:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return key


def test_development_key_is_generated_once_with_owner_only_permissions(tmp_path: Path) -> None:
    target = keys.ensure_generated_private_key(tmp_path / "keys")
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    first = target.read_bytes()
    assert keys.ensure_generated_private_key(tmp_path / "keys").read_bytes() == first
    assert list((tmp_path / "keys").glob(".jwt-*.tmp")) == []


def test_configured_key_and_previous_keys_are_published(
    tmp_path: Path, fresh_key_ring: Any
) -> None:
    current_path, previous_path = tmp_path / "current.pem", tmp_path / "previous.pem"
    _write_rsa(current_path)
    previous = _write_rsa(previous_path)
    public_only = tmp_path / "previous.pub.pem"
    public_only.write_bytes(
        previous.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )
    fresh_key_ring(
        jwt_private_key_file=current_path, jwt_previous_public_key_files=[str(public_only)]
    )

    ring = keys.get_key_ring()

    assert len(ring.verification_keys) == 2
    assert ring.current.kid == keys.jwk_thumbprint(ring.current.public_key)
    assert {jwk["kid"] for jwk in ring.jwks()["keys"]} == set(ring.verification_keys)
    assert keys.jwk_thumbprint(previous.public_key()) in ring.verification_keys


def test_production_without_key_fails_closed(fresh_key_ring: Any) -> None:
    fresh_key_ring(jwt_private_key_file=None, jwt_auto_generate_keys=False)
    with pytest.raises(ImproperlyConfigured, match="NEXUS_JWT_PRIVATE_KEY_FILE"):
        keys.get_key_ring()


def test_non_rsa_and_unreadable_keys_are_rejected(tmp_path: Path, fresh_key_ring: Any) -> None:
    ec_path = tmp_path / "ec.pem"
    ec_path.write_bytes(
        ec.generate_private_key(ec.SECP256R1()).private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    fresh_key_ring(jwt_private_key_file=ec_path)
    with pytest.raises(ImproperlyConfigured, match="RSA"):
        keys.get_key_ring()
    fresh_key_ring(jwt_private_key_file=tmp_path / "missing.pem")
    with pytest.raises(ImproperlyConfigured, match="Cannot load"):
        keys.get_key_ring()


@pytest.mark.django_db
def test_ensure_signing_key_command() -> None:
    output = StringIO()
    call_command("ensure_signing_key", stdout=output)
    assert "kid=" in output.getvalue()


@pytest.mark.django_db
def test_purge_expired_sessions_command(make_user: Any, login: Any) -> None:
    user = make_user()
    keep = login(user).tokens.session
    stale = login(user).tokens.session
    AuthSession.objects.filter(pk=stale.pk).update(revoked_at=timezone.now() - timedelta(days=45))
    call_command("purge_expired_sessions", "--days", "30", stdout=StringIO())
    assert list(AuthSession.objects.values_list("pk", flat=True)) == [keep.pk]


@pytest.mark.django_db
def test_sync_rbac_command_restores_the_catalog() -> None:
    Permission.objects.filter(code="audit:read").delete()
    call_command("sync_rbac", stdout=StringIO())
    assert Permission.objects.filter(code="audit:read").exists()
