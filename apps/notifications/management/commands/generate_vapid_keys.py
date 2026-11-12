"""Generate a VAPID key pair for web push.

    manage.py generate_vapid_keys                # print a public key (dry)
    manage.py generate_vapid_keys --write-env    # store both keys in .env

The private key is never printed.  Replacing the keys invalidates every
existing push subscription, so ``--force`` is needed when keys exist.
"""

import base64
import os
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from py_vapid import Vapid02

KEYS = ("VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY")


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def generate_keypair() -> tuple[str, str]:
    """``(public, private)`` as base64url: the 65-byte point and 32-byte scalar."""
    vapid = Vapid02()
    vapid.generate_keys()
    private = vapid.private_key.private_numbers().private_value.to_bytes(32, "big")
    public = vapid.public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return _b64url(public), _b64url(private)


class Command(BaseCommand):
    help = "Generate VAPID keys for web push (prints the public key only)."

    def add_arguments(self, parser):
        parser.add_argument("--write-env", action="store_true", help="Write both keys to the .env file.")
        parser.add_argument("--env-file", help="Path of the env file (default: <project>/.env).")
        parser.add_argument("--force", action="store_true", help="Replace keys that are already in the file.")

    def handle(self, *args, **options):
        public, private = generate_keypair()
        if not options["write_env"]:
            self.stdout.write(f"VAPID_PUBLIC_KEY={public}")
            self.stdout.write(
                "The private key was not stored. Run with --write-env to save the pair to .env."
            )
            return

        path = Path(options["env_file"] or Path(settings.BASE_DIR) / ".env")
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        present = [line for line in lines if line.split("=", 1)[0].strip() in KEYS and line.split("=", 1)[-1].strip()]
        if present and not options["force"]:
            raise CommandError(
                f"{path} already has VAPID keys. Use --force to replace them "
                "(existing push subscriptions will stop working)."
            )
        kept = [line for line in lines if line.split("=", 1)[0].strip() not in KEYS]
        content = "\n".join([*kept, f"VAPID_PUBLIC_KEY={public}", f"VAPID_PRIVATE_KEY={private}"]) + "\n"

        mode = path.stat().st_mode & 0o777 if path.exists() else 0o600
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".env.")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(content)
            os.chmod(tmp, mode)
            os.replace(tmp, path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
        self.stdout.write(f"VAPID_PUBLIC_KEY={public}")
        self.stdout.write(self.style.SUCCESS(
            f"Wrote VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY to {path}. Restart the server to enable push."
        ))
