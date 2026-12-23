#!/usr/bin/env bash
# Build the image, set the admin password and start the site.
# Run again at any time to change the password. Run as your Docker user, not root.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077

command -v docker >/dev/null || { echo "Docker is not installed."; exit 1; }
if ! docker info --format '{{.SecurityOptions}}' | grep -q rootless; then
  echo "Warning: this Docker daemon is not rootless. See 'Rootless Docker' in README.md."
fi

[ -f .env ] || { cp .env.example .env; echo "Created .env. Set BASE_PATH and TRUSTED_HOSTS in it."; }
mkdir -p secrets
chmod 700 secrets
docker build --quiet --tag bio-website:local . >/dev/null

# A throwaway container with no network. It gets only what it needs for one job.
# Pass --interactive only when piping something in, or it swallows the next answer you type.
helper() {
  docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges "$@"
}

# Store a secret so that only the app's user (10001) can read it. Under rootless
# Docker that is a subordinate UID on the host, so even you cannot read it back.
write_secret() {
  printf '%s' "$2" | helper --interactive --user 0:0 --cap-add CHOWN --cap-add DAC_OVERRIDE --cap-add FOWNER \
    --volume "$PWD/secrets:/out" bio-website:local \
    sh -c 'umask 077; cat > "/out/$1.tmp" && chown 10001:10001 "/out/$1.tmp" && chmod 0400 "/out/$1.tmp" && mv -f "/out/$1.tmp" "/out/$1"' sh "$1"
}

read -rsp "New admin password (at least 12 characters): " password; echo
read -rsp "Type it again: " repeat; echo
[ "$password" = "$repeat" ] || { echo "The passwords do not match."; exit 1; }
hash=$(printf '%s' "$password" | helper --interactive bio-website:local python -m app.cli hash-password)
unset password repeat
write_secret admin_password_hash "$hash"

read -rp "Also require a 6-digit authenticator app code at sign-in? [y/N] " answer
totp=""
if [[ "$answer" =~ ^[Yy] ]]; then
  totp=$(helper bio-website:local python -m app.cli new-totp)
  echo
  echo "Add this key to your authenticator app (time based, 6 digits). It is shown once:"
  echo "  $totp"
  echo
  read -rp "Press Enter when you have saved it."
fi
write_secret totp_secret "$totp"

docker compose up --detach --build --force-recreate
echo "Running on 127.0.0.1. Point nginx at it with host_nginx.conf.example."
