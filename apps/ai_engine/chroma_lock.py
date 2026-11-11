"""Cross-process lock around ChromaDB access.

Why this exists
---------------
ChromaDB's persistent client keeps each segment's state in memory and
rewrites the on-disk index whenever it changes.  Two processes that mutate the
same collection *at the same time* corrupt that index: the vector segment
stops advancing, so every vector written from then on lands in the
write-ahead log and the metadata store but never reaches the search index.
The tutor then answers "not found in your material" for material the student
really did upload.

This is not a hypothetical: the app runs a Django web process (serves chat,
reads vectors) and a Celery worker (indexes documents, writes vectors), and
both open a client on the same ``chroma_data`` directory.  ChromaDB's own
test suite only exercises several clients concurrently when each of them
points at its *own* database, so sharing one directory between processes is
outside what the library supports.

What this does
--------------
A lock file next to the ChromaDB directory that every process takes before
it touches the collection.  Access from another process is not blocked for
long: a single Chroma call is a matter of milliseconds, and the lock is
released as soon as the call returns.

The lock is re-entrant within a thread, so a locked call that happens to
touch the collection again does not deadlock.
"""

from __future__ import annotations

import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

__all__ = ["ChromaLockError", "chroma_lock", "lock_path_for"]


class ChromaLockError(RuntimeError):
    """Raised when the ChromaDB lock cannot be taken within the timeout."""


#: Name of the lock file, created inside the ChromaDB directory.
LOCK_FILENAME = ".studymate.chroma.lock"

#: How long to wait for the lock before giving up, in seconds.
DEFAULT_TIMEOUT = 30.0

#: Per-thread state: how deep we are into nested locked sections.
_local = threading.local()

#: A lock for the threads of *this* process.  The byte-range lock below only
#: separates processes: on Windows a second handle in the same process can
#: take a lock on a region the process already holds, so two threads of the
#: web process can be inside the collection at the same time.
_thread_lock = threading.RLock()


def lock_path_for(chroma_dir: str | os.PathLike) -> Path:
    """Return the path of the lock file that guards ``chroma_dir``."""
    return Path(chroma_dir) / LOCK_FILENAME


def _try_acquire(handle: int) -> bool:
    """Try to take the lock once; return True when it was taken."""
    if os.name == "nt":
        import msvcrt

        # ``locking`` works on a byte range relative to the file position.
        os.lseek(handle, 0, os.SEEK_SET)
        try:
            msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    import fcntl

    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _release(handle: int) -> None:
    """Give the lock back."""
    if os.name == "nt":
        import msvcrt

        os.lseek(handle, 0, os.SEEK_SET)
        try:
            msvcrt.locking(handle, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        return

    import fcntl

    try:
        fcntl.flock(handle, fcntl.LOCK_UN)
    except OSError:
        pass


@contextmanager
def chroma_lock(
    chroma_dir: str | os.PathLike,
    timeout: float = DEFAULT_TIMEOUT,
) -> Iterator[None]:
    """Hold the ChromaDB lock for ``chroma_dir`` for the duration of the block.

    Args:
        chroma_dir: the ChromaDB directory that is being protected.
        timeout: how long to wait for the lock before raising
            :class:`ChromaLockError`.

    Raises:
        ChromaLockError: when the lock could not be taken within ``timeout``.
    """
    depth = getattr(_local, "depth", 0)
    if depth:
        # Already held by this thread: nesting is allowed and the outer
        # section keeps the lock.
        _local.depth = depth + 1
        try:
            yield
        finally:
            _local.depth = depth
        return

    path = lock_path_for(chroma_dir)
    path.parent.mkdir(parents=True, exist_ok=True)

    if not _thread_lock.acquire(timeout=timeout):
        raise ChromaLockError(
            f"Could not take the ChromaDB lock on '{path}' within "
            f"{timeout:g} seconds. Another thread is using the vector store."
        )
    try:
        handle = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o666)
        try:
            # Windows cannot lock a region past the end of the file, so make
            # sure there is at least one byte to lock.
            if os.fstat(handle).st_size == 0:
                os.write(handle, b"\0")

            deadline = time.monotonic() + timeout
            while not _try_acquire(handle):
                if time.monotonic() >= deadline:
                    raise ChromaLockError(
                        f"Could not take the ChromaDB lock on '{path}' within "
                        f"{timeout:g} seconds. Another process is using the "
                        f"vector store."
                    )
                time.sleep(0.02)

            _local.depth = 1
            try:
                yield
            finally:
                _local.depth = 0
                _release(handle)
        finally:
            os.close(handle)
    finally:
        _thread_lock.release()
