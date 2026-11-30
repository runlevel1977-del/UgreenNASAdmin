# -*- coding: utf-8 -*-
"""Optional extension filter for folder transfers.

An empty filter copies every file. A typed filter keeps files whose last
suffix matches, without deleting anything else.
"""

from __future__ import annotations

import os
import posixpath
import re
import shlex

_TOKEN_RE = re.compile(r"[A-Za-z0-9]{1,16}\Z")
_SPLIT_RE = re.compile(r"[,;\s]+")
_MAX_EXTENSIONS = 20


class ExtensionFilterError(ValueError):
    """One typed token is not a file extension."""

    def __init__(self, token: str) -> None:
        self.token = token
        super().__init__(token)


def parse_extensions(raw: str) -> tuple[str, ...]:
    """Parse text such as ``fits, fit *.jpg`` into lowercase extensions.

    An empty string means no filter. A leading ``*.`` or ``.`` is ignored.
    Raises ExtensionFilterError when a token is not 1–16 letters or digits,
    or when more than 20 extensions are given.

    Args:
        raw: Text from the filter field.

    Returns:
        Extensions in first-seen order, without dots.
    """
    text = (raw or "").strip()
    if not text:
        return ()
    seen: dict[str, None] = {}
    for part in _SPLIT_RE.split(text):
        token = part.strip()
        if not token:
            continue
        body = token
        if body.startswith("*."):
            body = body[2:]
        elif body.startswith("."):
            body = body[1:]
        elif body.startswith("*"):
            body = body[1:]
        if not body or _TOKEN_RE.fullmatch(body) is None:
            raise ExtensionFilterError(token)
        seen.setdefault(body.lower(), None)
        if len(seen) > _MAX_EXTENSIONS:
            raise ExtensionFilterError(token)
    return tuple(seen)


def file_extension(name: str) -> str:
    """Return the suffix after the last dot, lowercased.

    Names without a dot, and names that end in a dot, return an empty string.
    Only the last suffix counts, so ``image.fits`` is ``fits``.

    Args:
        name: File name or path.

    Returns:
        The extension without the dot, or ``""``.
    """
    base = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    if "." not in base:
        return ""
    ext = base.rsplit(".", 1)[-1]
    if not ext:
        return ""
    return ext.lower()


def name_matches(name: str, extensions: tuple[str, ...]) -> bool:
    """Return True when no filter is set or the last suffix is listed.

    Args:
        name: File name or path.
        extensions: Lowercase extensions from parse_extensions.

    Returns:
        Whether this file is part of the transfer.
    """
    if not extensions:
        return True
    return file_extension(name) in extensions


def rsync_glob(ext: str) -> str:
    """Build a case-insensitive rsync include glob for one extension.

    Args:
        ext: Lowercase letters and digits only.

    Returns:
        A pattern such as ``*.[fF][iI][tT][sS]``.
    """
    parts: list[str] = []
    for ch in ext:
        lower = ch.lower()
        if "a" <= lower <= "z":
            parts.append(f"[{lower}{lower.upper()}]")
        else:
            parts.append(ch)
    return "*." + "".join(parts)


def rsync_filtered_dir_command(src: str, dest_dir: str, extensions: tuple[str, ...]) -> str:
    """Build an rsync command that copies one directory with an extension filter.

    Matching files land in ``dest_dir/<folder name>``. Other files stay where
    they are. Nothing is deleted on either side. Empty directories that only
    held skipped files are not created at the destination.

    Args:
        src: Absolute source directory on the NAS.
        dest_dir: Absolute destination directory on the NAS.
        extensions: Non-empty lowercase extensions.

    Returns:
        A bash command string.
    """
    if not extensions:
        raise ValueError("extensions required")
    src_clean = src.rstrip("/")
    target = posixpath.join(dest_dir.rstrip("/"), posixpath.basename(src_clean))
    argv = ["rsync", "-aH", "-m"]
    for ext in extensions:
        argv.append("--include=" + rsync_glob(ext))
    argv.extend(["--include=*/", "--exclude=*", "--", src_clean + "/", target])
    return " ".join(shlex.quote(part) for part in argv)


def count_local_files(root: str, extensions: tuple[str, ...]) -> tuple[int, int]:
    """Count regular files under a local folder.

    Args:
        root: Local directory.
        extensions: Lowercase extensions. Empty counts every file as a match.

    Returns:
        ``(matching, skipped)``.
    """
    match = 0
    skip = 0
    for _dirpath, _dirs, files in os.walk(root):
        for fn in files:
            if name_matches(fn, extensions):
                match += 1
            else:
                skip += 1
    return match, skip


def remote_count_script(directories: list[str], extensions: tuple[str, ...]) -> str:
    """Build a remote script that prints ``UG_FILTER <match> <skip>``.

    The last suffix is compared case-insensitively, same as file_extension.
    Find errors are discarded so a permission note cannot change the numbers.

    Args:
        directories: Absolute NAS directories.
        extensions: Non-empty lowercase extensions.

    Returns:
        A bash script.
    """
    if not directories or not extensions:
        raise ValueError("directories and extensions required")
    allow = " ".join(extensions)
    quoted_dirs = " ".join(shlex.quote(path) for path in directories)
    return (
        f"find {quoted_dirs} -type f 2>/dev/null | awk -v allow={shlex.quote(allow)} '"
        'BEGIN { n = split(allow, a, " "); for (i = 1; i <= n; i++) ok[a[i]] = 1 } '
        "{ b = $0; sub(/.*\\//, \"\", b); mcount = split(b, q, /[.]/); "
        'if (mcount >= 2 && q[mcount] != "") { ext = tolower(q[mcount]); '
        "if (ext in ok) hit++; else miss++ } else miss++ } "
        'END { printf "UG_FILTER %d %d\\n", hit + 0, miss + 0 }\''
    )


def parse_remote_count(output: str) -> tuple[int, int] | None:
    """Read ``UG_FILTER <match> <skip>`` from a remote command result.

    Args:
        output: Combined stdout. Extra lines are ignored.

    Returns:
        The two counts, or None when the marker is missing.
    """
    for line in (output or "").splitlines():
        parts = line.strip().split()
        if len(parts) == 3 and parts[0] == "UG_FILTER" and parts[1].isdigit() and parts[2].isdigit():
            return int(parts[1]), int(parts[2])
    return None
