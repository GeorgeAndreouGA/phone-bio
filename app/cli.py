"""python -m app.cli new-totp: print a key for TOTP_SECRET in .env."""

import base64
import secrets
import sys


def main(argv: list[str]) -> int:
    if argv == ["new-totp"]:
        print(base64.b32encode(secrets.token_bytes(20)).decode())
        return 0
    print("usage: python -m app.cli new-totp", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
