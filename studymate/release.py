"""The release identifier of the running code.

The same string tags the Sentry events (server and browser), is shown by
``/api/config/`` and is written into every backup manifest, so a crash
report, a log line and a backup can all be tied to one version of the code.

Resolution order:

1. ``SENTRY_RELEASE`` from the environment (the Docker image sets it from
   the ``GIT_SHA`` build argument);
2. the commit ``HEAD`` points at in a git checkout, read from the files in
   ``.git`` (no subprocess, so it is cheap enough for settings import);
3. ``studymate@unknown``.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

_SHA_RE = re.compile(r"^[0-9a-f]{40}$")


def git_sha(base_dir: Path) -> str:
    """The full commit sha of ``HEAD`` in ``base_dir``, or ``""``."""
    git_dir = Path(base_dir) / ".git"
    try:
        head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    if _SHA_RE.match(head):  # detached HEAD
        return head
    if not head.startswith("ref: "):
        return ""
    ref = head[5:].strip()
    try:
        sha = (git_dir / ref).read_text(encoding="utf-8").strip()
        if _SHA_RE.match(sha):
            return sha
    except OSError:
        pass
    # The ref may only exist in packed-refs after a ``git gc``.
    try:
        for line in (git_dir / "packed-refs").read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[1] == ref and _SHA_RE.match(parts[0]):
                return parts[0]
    except OSError:
        pass
    return ""


def release_name(base_dir: Path) -> str:
    """The release identifier, see the module docstring."""
    explicit = os.getenv("SENTRY_RELEASE", "").strip()
    if explicit:
        return explicit
    sha = git_sha(base_dir)
    return f"studymate@{sha[:12]}" if sha else "studymate@unknown"
