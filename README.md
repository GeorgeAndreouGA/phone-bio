# Bio website

A biography that looks like a phone. Each part of the CV is an app; on a real phone the site
fills the screen. The owner signs in at `/admin` and edits the same phone: add, move, restyle
and delete apps, type straight into them, edit the home screen, and download the CV as a PDF.

Python (Flask), SQLite, WeasyPrint for the PDF. No external requests: fonts, icons and
wallpapers are in the repository.

## Install on a server

Needs Docker Engine with the compose plugin, and nginx on the host. Images build on x86-64;
all Python wheels also exist for arm64 (Raspberry Pi 64-bit), which has not been run.

### 1. Rootless Docker (do this once)

Run Docker as an ordinary user, so a container escape does not give root. On Debian, Ubuntu or
Raspberry Pi OS with [Docker's apt repository](https://docs.docker.com/engine/install/):

```sh
sudo apt-get install -y uidmap dbus-user-session docker-ce-rootless-extras docker-compose-plugin
sudo systemctl disable --now docker.service docker.socket   # only if nothing else uses it
sudo adduser --disabled-password bio
sudo loginctl enable-linger bio                             # keeps containers running after logout
```

Without this, rootless Docker **silently ignores the CPU limit** (cgroup delegation):

```sh
sudo mkdir -p /etc/systemd/system/user@.service.d
printf '[Service]\nDelegate=cpu cpuset io memory pids\n' | sudo tee /etc/systemd/system/user@.service.d/delegate.conf
sudo systemctl daemon-reload
```

On a Raspberry Pi the memory controller is often off. If `grep cgroup_disable=memory /proc/cmdline`
prints something, add `cgroup_enable=memory cgroup_memory=1` to the end of the single line in
`/boot/firmware/cmdline.txt`, then reboot.

Now log in as `bio` (over SSH, or `sudo machinectl shell bio@`, not plain `su`):

```sh
dockerd-rootless-setuptool.sh install
echo 'export DOCKER_HOST=unix://$XDG_RUNTIME_DIR/docker.sock' >> ~/.bashrc && . ~/.bashrc
systemctl --user enable --now docker
docker info | grep -E 'rootless|Cgroup'     # expect: rootless, Cgroup Version: 2
```

### 2. Start the site

As `bio`, clone the repository, then:

```sh
cp .env.example .env    # set BASE_PATH (e.g. /example) and TRUSTED_HOSTS (your domain)
./scripts/setup.sh      # asks for the admin password, then builds and starts
```

### 3. nginx

Copy [`host_nginx.conf.example`](host_nginx.conf.example) to `/etc/nginx/conf.d/bio.conf`,
change the domain, certificate paths and `/example`, then `sudo nginx -t && sudo systemctl reload nginx`.
The site is at `https://your.domain/example/`, the editor at `/example/admin`.

The editor only opens from private addresses, so use it from home, or over a VPN.

## Settings (`.env`)

| Name | Meaning |
|---|---|
| `BASE_PATH` | Path under the domain. Empty serves from the root. Must match nginx. |
| `APP_PORT` | Port on 127.0.0.1 (default 8080). |
| `TRUSTED_HOSTS` | Domains the app answers to. The downloaded PDF prints the site's address, using the domain in your browser (or the first one here, if you are on a local address). |
| `ADMIN_USERNAME` | Default `admin`. |
| `ADMIN_ALLOWED_CIDRS` | Networks that may use the editor. Keep nginx's `allow` list the same. |
| `COOKIE_SECURE`, `TRUST_PROXY` | Leave `true` in production. |

After changing `.env`: `docker compose up -d`.

## Everyday tasks

- **Change the password** or turn the authenticator code on or off: run `./scripts/setup.sh` again.
  Old sessions end.
- **Back up:** `./scripts/backup.sh` (restore steps are inside the script).
- **Update:** `git pull && docker compose build --pull && docker compose up -d`. Rebuild now and
  then even without changes, to pick up Ubuntu security updates. Dependabot proposes newer
  dependencies and base images.
- **Logs:** `docker compose logs -f web` (sign-ins, failures, refused addresses, saves).

## Security measures

**Container**
- Rootless Docker daemon (step 1); the process also runs as an unprivileged user (10001).
- All capabilities dropped, `no-new-privileges`, default seccomp profile.
- Read-only filesystem; `/tmp` is a small `noexec` tmpfs; setuid bits removed from the image.
- Memory, CPU, process and file-descriptor limits; bounded logs; healthcheck.
- Published on `127.0.0.1` only. The container network has no route to the internet.
- Code owned by root and read-only to the app; data folder `0700`; secret files `0400`, readable
  only by the app (under rootless Docker not even by the `bio` user).
- Base image pinned by digest, Python packages pinned with hashes.

**Application**
- Admin limited by network in nginx and again in the app; a request without the proxy's
  address header is refused.
- Argon2id password; optional one-time code (TOTP, each code works once).
- 5 wrong sign-ins per address (30 overall) lock sign-in for 15 minutes; nginx also rate limits.
- Server-side sessions (30 minutes idle, 8 hours at most), `Secure` `HttpOnly` `SameSite=Strict`
  cookies, CSRF tokens and an Origin check.
- Strict Content-Security-Policy (no inline script or style), frame and MIME-sniffing protection,
  HSTS at nginx.
- Input is plain text, validated field by field; links may only be `https`, `http`, `mailto`, `tel`.
- The PDF renderer can read only the app's own static files.

**Not included:** a web application firewall or fail2ban, image scanning in CI, encryption of the
data volume, and AppArmor inside rootless Docker (Docker does not support it there). Keep the host
patched, use SSH keys, and allow only ports 80, 443 and SSH through the firewall.

**Your data:** contacts show on the public site unless you untick "Website" for them.
`app/seed.json` holds made-up starting content. Type your own in the editor, so that it stays in
the database and out of the repository.

## Development

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt && pip install -r requirements-dev.txt
pytest
```

PDF tests need Pango (`libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0`).
`app/seed.json` is only used to fill an empty database; after that, edit in the admin.

Fonts: Literata and Commissioner, SIL Open Font License (`app/static/fonts/`).
