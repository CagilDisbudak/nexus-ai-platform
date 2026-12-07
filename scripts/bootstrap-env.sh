#!/usr/bin/env sh
# Create .env from .env.example, replacing every `change-me` value with a freshly generated secret.
# Usage: scripts/bootstrap-env.sh [--force]
set -eu

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TARGET="$ROOT/.env"

generate() {
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex 32
  else
    python3 -c 'import secrets; print(secrets.token_hex(32))'
  fi
}

# Derived setting: the collector authenticates to Langfuse with base64("<public key>:<secret key>").
derive_langfuse_auth() {
  target="$1"
  grep -q '^NEXUS_LANGFUSE_OTLP_AUTH=' "$target" && return 0
  public="$(grep '^NEXUS_LANGFUSE_PUBLIC_KEY=' "$target" | cut -d= -f2-)"
  secret="$(grep '^NEXUS_LANGFUSE_SECRET_KEY=' "$target" | cut -d= -f2-)"
  [ -n "$public" ] && [ -n "$secret" ] || return 0
  printf 'NEXUS_LANGFUSE_OTLP_AUTH=%s\n' "$(printf '%s:%s' "$public" "$secret" | base64 | tr -d '\n')" >>"$target"
}

if [ -f "$TARGET" ] && [ "${1:-}" != "--force" ]; then
  # Keep existing values; append settings introduced since the file was created.
  added=0
  while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in ''|\#*) continue ;; esac
    key="${line%%=*}"
    if ! grep -q "^${key}=" "$TARGET"; then
      value="${line#*=}"
      [ "$value" = "change-me" ] && value="$(generate)"
      printf '%s=%s\n' "$key" "$value" >>"$TARGET"
      added=$((added + 1))
    fi
  done <"$ROOT/.env.example"
  derive_langfuse_auth "$TARGET"
  echo ".env exists; kept current values and added ${added} new setting(s)."
  exit 0
fi

umask 077
tmp="$(mktemp "$ROOT/.env.XXXXXX")"
while IFS= read -r line || [ -n "$line" ]; do
  case "$line" in
    *=change-me) printf '%s=%s\n' "${line%%=*}" "$(generate)" >>"$tmp" ;;
    *) printf '%s\n' "$line" >>"$tmp" ;;
  esac
done <"$ROOT/.env.example"
derive_langfuse_auth "$tmp"
mv "$tmp" "$TARGET"
echo "Created .env with generated secrets (permissions 600)."
