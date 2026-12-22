"""File I/O details that differ per OS."""

from __future__ import annotations

import os

from . import IS_WINDOWS


def flush_to_disk(fd: int) -> None:
    """Push written data to the storage (for a network share: to the server).

    Called before re-reading a freshly copied file for verification, so the
    check reads what the server stored rather than what is still in flight.
    """
    os.fsync(fd)


def drop_file_cache(fd: int) -> bool:
    """Ask the OS to forget its cached pages for ``fd``. Returns True if done.

    Linux: ``posix_fadvise(DONTNEED)`` — after a flush, the next read of the file
    goes back to the storage (the NAS for a CIFS/NFS mount) instead of being
    served from local RAM, so a verification hash really checks the server copy.
    Windows: no portable equivalent from Python; the verification then reads
    through the SMB client cache (still catches local/transfer errors).
    """
    if IS_WINDOWS or not hasattr(os, "posix_fadvise"):
        return False
    try:
        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
    except OSError:
        return False
    return True
