# Bio website

A biography that looks like a phone. Each part of the CV is an app; on a real phone the site
fills the screen. The owner signs in at `/admin` and edits the same phone: add, move, restyle
and delete apps, type straight into them, edit the home screen, and download the CV as a PDF.

Python (Flask), SQLite, WeasyPrint for the PDF. No external requests: fonts, icons and
wallpapers are in the repository.

## Install on a server

Needs Docker with the compose plugin, and nginx on the host. Images build on x86-64; all Python
wheels also exist for arm64 (Raspberry Pi 64-bit), which has not been run.

### 1. Set your values

```sh
cp .env.example .env    # set ADMIN_PASSWORD, BASE_PATH (e.g. /example) and TRUSTED_HOSTS (your domain)
```

The port and the memory, CPU and process limits are in `docker-compose.yml`, if you want others.

### 2. Start

```sh
docker compose build
docker compose up -d
```

The site now listens on `127.0.0.1:8080`.

### 3. nginx

Copy [`host_nginx.conf.example`](host_nginx.conf.example) to `/etc/nginx/conf.d/bio.conf`,
change the domain, certificate paths and `/example`, then `sudo nginx -t && sudo systemctl reload nginx`.
The site is at `https://your.domain/example/`, the editor at `/example/admin`.

The editor only opens from private addresses, so use it from home, or over a VPN.

## Settings (`.env`)

| Name | Meaning |
|---|---|
| `ADMIN_PASSWORD` | Required, 12 characters or more. Keep it in single quotes. |
| `TOTP_SECRET` | Optional authenticator app key, asked for at sign-in. `.env.example` shows how to make one. |
| `BASE_PATH` | Path under the domain. Empty serves from the root. Must match nginx. |
| `APP_PORT` | Port on 127.0.0.1 (default 8080). |
| `TRUSTED_HOSTS` | Domains the app answers to. |
| `SITE_URL` | Public address printed on the downloaded PDF, path included, e.g. `example.com/example`. Empty prints the domain in your browser (or the first of `TRUSTED_HOSTS`, if you are on a local address) followed by `BASE_PATH`. |
| `ADMIN_USERNAME` | Default `admin`. |
| `ADMIN_ALLOWED_CIDRS` | Networks that may use the editor. Keep nginx's `allow` list the same. |
| `COOKIE_SECURE`, `TRUST_PROXY` | Leave `true` in production. |

After changing `.env`: `docker compose up -d`.

## Everyday tasks

- **Change the password** or the authenticator key: edit `.env`, then `docker compose up -d`.
  Every restart of the container signs the editor out.
- **Back up:** `./scripts/backup.sh` (restore steps are inside the script).
- **Update:** `git pull && docker compose build --pull && docker compose up -d`. Rebuild now and
  then even without changes, to pick up Ubuntu security updates. Dependabot proposes newer
  dependencies and base images.
- **Logs:** `docker compose logs -f web` (sign-ins, failures, refused addresses, saves).

## Security measures

**Container**
- The app runs as an unprivileged user (10001) inside the container, not as root.
- All capabilities dropped, `no-new-privileges`, default seccomp profile.
- Read-only filesystem; `/tmp` is a small `noexec` tmpfs; setuid bits removed from the image.
- Memory, CPU, process and file-descriptor limits; bounded logs; healthcheck. A Raspberry Pi
  ignores the memory limit unless `cgroup_enable=memory cgroup_memory=1` is in
  `/boot/firmware/cmdline.txt`.
- Published on `127.0.0.1` only. The container network has no route to the internet.
- Code owned by root and read-only to the app; data folder `0700`.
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

**Your password** is plain text in `.env` and in the container's settings. Anyone who can run
`docker` on the server can read it, so keep `.env` to yourself (`chmod 600 .env`).

**Not included:** a web application firewall or fail2ban, image scanning in CI, and encryption of
the data volume. Keep the host patched, use SSH keys, and allow only ports 80, 443 and SSH through
the firewall.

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
