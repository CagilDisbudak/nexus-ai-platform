#!/usr/bin/env sh
# Create .env from .env.example, replacing every `change-me` value with a freshly generated secret.
# Usage: scripts/bootstrap-env.sh [--force]
set -eu

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TARGET="$ROOT/.env"

if [ -f "$TARGET" ] && [ "${1:-}" != "--force" ]; then
  echo ".env already exists; keeping it (use --force to regenerate secrets, which resets local data access)."
  exit 0
fi

generate() {
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex 32
  else
    python3 -c 'import secrets; print(secrets.token_hex(32))'
  fi
}

umask 077
tmp="$(mktemp "$ROOT/.env.XXXXXX")"
while IFS= read -r line || [ -n "$line" ]; do
  case "$line" in
    *=change-me) printf '%s=%s\n' "${line%%=*}" "$(generate)" >>"$tmp" ;;
    *) printf '%s\n' "$line" >>"$tmp" ;;
  esac
done <"$ROOT/.env.example"
mv "$tmp" "$TARGET"
echo "Created .env with generated secrets (permissions 600)."
