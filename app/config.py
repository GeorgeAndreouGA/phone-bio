"""All settings come from environment variables, which docker compose fills from .env."""

import base64
import binascii
import ipaddress
import os
import re
from dataclasses import dataclass
from pathlib import Path

from argon2 import PasswordHasher

BASE_PATH_PATTERN = re.compile(r"(/[A-Za-z0-9_-]+)*")
# A domain with an optional port and path, e.g. example.com/example.
SITE_URL_PATTERN = re.compile(r"(?:[\w-]+\.)+[\w-]+(?::\d{1,5})?(?:/[\w.~%-]+)*")
MIN_PASSWORD_LENGTH, MAX_PASSWORD_LENGTH = 12, 256
PRIVATE_NETWORKS = "127.0.0.0/8,::1/128,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,fc00::/7"


def _flag(name: str, default: bool) -> bool:
    value = os.environ.get(name, "").strip().lower()
    if not value:
        return default
    if value not in ("true", "false"):
        raise RuntimeError(f"{name} must be 'true' or 'false', got {value!r}")
    return value == "true"


def _password_hash() -> str:
    password = os.environ.get("ADMIN_PASSWORD", "")
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise RuntimeError(f"Set ADMIN_PASSWORD in .env: {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters.")
    return PasswordHasher().hash(password)  # argon2id; the app keeps only the hash


def _totp_secret() -> str:
    """The optional authenticator key, or "" to sign in with the password alone."""
    secret = "".join(os.environ.get("TOTP_SECRET", "").split()).upper()
    if not secret:
        return ""
    try:
        base64.b32decode(secret + "=" * (-len(secret) % 8))
        valid = len(secret) >= 16
    except binascii.Error:
        valid = False
    if not valid:
        raise RuntimeError("TOTP_SECRET must be an authenticator key: 16 or more of A-Z and 2-7.")
    return secret


def normalise_base_path(value: str) -> str:
    value = value.strip().rstrip("/")
    if value and not value.startswith("/"):
        value = "/" + value
    if not BASE_PATH_PATTERN.fullmatch(value):
        raise RuntimeError(f"BASE_PATH {value!r} may only contain letters, digits, '-', '_' and '/'")
    return value


def normalise_site_url(value: str) -> str:
    """The address without "https://" and trailing slashes, or "" if unset."""
    address = re.sub(r"^https?://", "", value.strip(), flags=re.IGNORECASE).rstrip("/")
    if address and not SITE_URL_PATTERN.fullmatch(address):
        raise RuntimeError(f"SITE_URL {value!r} must be a web address, e.g. example.com/example")
    return address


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
    site_url: str = ""
    session_idle_seconds: int = 30 * 60
    session_max_seconds: int = 8 * 60 * 60

    @classmethod
    def from_env(cls) -> "Config":
        env = os.environ
        hosts = [h.strip() for h in env.get("TRUSTED_HOSTS", "").split(",") if h.strip()]
        networks = env.get("ADMIN_ALLOWED_CIDRS", "").strip() or PRIVATE_NETWORKS

        return cls(
            data_dir=Path(env.get("DATA_DIR", "/data")),
            password_hash=_password_hash(),
            base_path=normalise_base_path(env.get("BASE_PATH", "")),
            totp_secret=_totp_secret(),
            admin_username=env.get("ADMIN_USERNAME", "").strip() or "admin",
            admin_networks=tuple(ipaddress.ip_network(n.strip()) for n in networks.split(",")),
            trust_proxy=_flag("TRUST_PROXY", True),
            cookie_secure=_flag("COOKIE_SECURE", True),
            # The container healthcheck calls 127.0.0.1, so it is always trusted.
            trusted_hosts=hosts + ["127.0.0.1", "localhost"] if hosts else None,
            site_url=normalise_site_url(env.get("SITE_URL", "")),
        )
