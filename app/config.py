"""All settings come from environment variables; secrets come from files."""

import ipaddress
import os
import re
from dataclasses import dataclass
from pathlib import Path

BASE_PATH_PATTERN = re.compile(r"(/[A-Za-z0-9_-]+)*")
PRIVATE_NETWORKS = "127.0.0.0/8,::1/128,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,fc00::/7"


def _flag(name: str, default: bool) -> bool:
    value = os.environ.get(name, "").strip().lower()
    if not value:
        return default
    if value not in ("true", "false"):
        raise RuntimeError(f"{name} must be 'true' or 'false', got {value!r}")
    return value == "true"


def _read_secret(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return ""


def normalise_base_path(value: str) -> str:
    value = value.strip().rstrip("/")
    if value and not value.startswith("/"):
        value = "/" + value
    if not BASE_PATH_PATTERN.fullmatch(value):
        raise RuntimeError(f"BASE_PATH {value!r} may only contain letters, digits, '-', '_' and '/'")
    return value


@dataclass(frozen=True)
class Config:
    data_dir: Path
    password_hash: str
    base_path: str = ""
    totp_secret: str = ""
    admin_username: str = "admin"
    admin_networks: tuple = tuple(ipaddress.ip_network(n) for n in PRIVATE_NETWORKS.split(","))
    trust_proxy: bool = True
    cookie_secure: bool = True
    trusted_hosts: list | None = None
    session_idle_seconds: int = 30 * 60
    session_max_seconds: int = 8 * 60 * 60

    @classmethod
    def from_env(cls) -> "Config":
        env = os.environ
        password_hash = _read_secret(env.get("ADMIN_PASSWORD_HASH_FILE", "/run/secrets/admin_password_hash"))
        if not password_hash.startswith("$argon2id$"):
            raise RuntimeError("No admin password set. Run scripts/setup.sh first.")

        hosts = [h.strip() for h in env.get("TRUSTED_HOSTS", "").split(",") if h.strip()]
        networks = env.get("ADMIN_ALLOWED_CIDRS", "").strip() or PRIVATE_NETWORKS

        return cls(
            data_dir=Path(env.get("DATA_DIR", "/data")),
            password_hash=password_hash,
            base_path=normalise_base_path(env.get("BASE_PATH", "")),
            totp_secret=_read_secret(env.get("TOTP_SECRET_FILE", "/run/secrets/totp_secret")),
            admin_username=env.get("ADMIN_USERNAME", "").strip() or "admin",
            admin_networks=tuple(ipaddress.ip_network(n.strip()) for n in networks.split(",")),
            trust_proxy=_flag("TRUST_PROXY", True),
            cookie_secure=_flag("COOKIE_SECURE", True),
            # The container healthcheck calls 127.0.0.1, so it is always trusted.
            trusted_hosts=hosts + ["127.0.0.1", "localhost"] if hosts else None,
        )
