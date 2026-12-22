from __future__ import annotations

import base64
import getpass
import hashlib
import secrets
from pathlib import Path


def encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def main() -> int:
    destination = Path(__file__).resolve().parents[1] / "api" / "auth.local.env"
    if destination.exists():
        print("api/auth.local.env already exists; leaving it unchanged.")
        return 1

    username = input("Local handler username [PolicyHandler]: ").strip() or "PolicyHandler"
    while True:
        password = getpass.getpass("Local handler password (12+ characters): ")
        confirmation = getpass.getpass("Confirm password: ")
        if password != confirmation:
            print("Passwords do not match. Try again.")
        elif len(password) < 12:
            print("Use at least 12 characters.")
        else:
            break

    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    password_hash = f"scrypt:{encode(salt)}:{encode(derived)}"
    jwt_secret = secrets.token_urlsafe(48)
    destination.write_text(
        f"AUTH_USERNAME={username}\nAUTH_ROLE=admin\nAUTH_PASSWORD_HASH={password_hash}\nJWT_SECRET_KEY={jwt_secret}\n",
        encoding="utf-8",
    )
    print(f"Created ignored local credentials at {destination.relative_to(destination.parents[1])}.")
    print("Start Docker Compose, then sign in with the username you entered and your password.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())