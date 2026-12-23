"""Small helpers used by scripts/setup.sh."""

import base64
import secrets
import sys

from argon2 import PasswordHasher

MIN_PASSWORD_LENGTH = 12


def main(argv: list[str]) -> int:
    if argv == ["hash-password"]:
        password = sys.stdin.read()
        if not MIN_PASSWORD_LENGTH <= len(password) <= 256:
            print(f"The password needs {MIN_PASSWORD_LENGTH} to 256 characters.", file=sys.stderr)
            return 1
        print(PasswordHasher().hash(password))  # argon2id
        return 0
    if argv == ["new-totp"]:
        print(base64.b32encode(secrets.token_bytes(20)).decode())
        return 0
    print("usage: python -m app.cli hash-password | new-totp", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
