"""Bounded local IO helpers. No network, inference or credential logging.

These checks complement OS isolation; they do not defend against a process
with the same UID racing every pathname or a privileged host administrator.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import stat
from typing import Any


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field")
        result[key] = value
    return result


def strict_json_loads(data: str | bytes) -> Any:
    def reject_constant(_value: str) -> None:
        raise ValueError("Non-finite JSON value")
    return json.loads(data, object_pairs_hook=_unique_pairs, parse_constant=reject_constant)


def canonical_path(value: str | Path) -> Path:
    path = Path(value).expanduser().absolute()
    if os.name == "nt":
        _windows_local_path(path)
        return path
    if path.resolve(strict=False) != path or path.is_symlink():
        raise ValueError("Non-canonical or symlinked private path")
    return path


def _private_stat(info: os.stat_result, *, root_allowed: bool = False,
                  path: Path | None = None, fd: int | None = None) -> None:
    if os.name == "nt":
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError("A private file must be regular and have one link")
        _windows_private_acl(path, fd=fd)
        return
    owners = {os.geteuid(), 0} if root_allowed else {os.geteuid()}
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or info.st_uid not in owners or stat.S_IMODE(info.st_mode) & 0o077):
        raise ValueError("Private file requires one regular inode, correct owner and private mode")


def _sqlite_directory(directory: Path, *, create: bool) -> None:
    if os.name == "nt":
        if create:
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        _windows_private_acl(directory, directory=True)
        return

    # SQLite reopens by name and manages its own journal/WAL/SHM. Protect the
    # directory entries, including names that do not exist yet. Walk BEFORE
    # creating anything so an unsuitable ancestor is never populated.
    uid = os.geteuid()
    home = Path.home()
    private_tree = False
    home_group = None
    for part in (*reversed(directory.parents), directory):
        try:
            info = part.lstat()
        except FileNotFoundError:
            if not create:
                raise
            part.mkdir(mode=0o700, exist_ok=True)
            info = part.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0, uid):
            raise ValueError("SQLite requires a directory tree owned by the user or root")
        mode = stat.S_IMODE(info.st_mode)
        if part == directory:
            if mode & 0o022:
                raise ValueError("SQLite directory must not be writable by group or others")
        elif not private_tree and not mode & stat.S_ISVTX:
            # In a user's group-searchable home, existing group-managed
            # ancestors rely on that same Unix group being trusted. Do not
            # extend this exception to other groups or the database directory.
            if mode & 0o002 or (mode & 0o020 and info.st_gid != home_group):
                raise ValueError("SQLite directory has a replaceable ancestor")
        if info.st_uid == uid and not mode & 0o011:
            private_tree = True
        if part == home and info.st_uid == uid and not mode & 0o001:
            home_group = info.st_gid


def reserve_private(value: str | Path, *, exclusive: bool = False) -> Path:
    """Reserve a private SQLite file under POSIX mode bits or a verified Windows DACL."""
    path = canonical_path(value)
    _sqlite_directory(path.parent, create=True)
    flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0)
    try:
        fd = os.open(path, flags, 0o600)
    except FileExistsError:
        if exclusive:
            raise ValueError("Destination already exists") from None
        flags = os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
        fd = os.open(path, flags)
    try:
        _private_stat(os.fstat(fd), fd=fd)
    finally:
        os.close(fd)
    # Never let SQLite follow hostile WAL/SHM/journal files either.
    for suffix in ('-wal', '-shm', '-journal'):
        sidecar = Path(str(path) + suffix)
        if sidecar.exists() or sidecar.is_symlink():
            if sidecar.is_symlink():
                raise ValueError("Symlinked SQLite sidecar")
            _private_stat(sidecar.lstat(), path=sidecar)
    return path


def read_private(value: str | Path, *, limit: int, root_allowed: bool = True) -> bytes:
    path = canonical_path(value)
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    fd = os.open(path, flags | getattr(os, 'O_BINARY', 0))
    try:
        info = os.fstat(fd)
        _private_stat(info, root_allowed=root_allowed, fd=fd)
        if info.st_size > limit:
            raise ValueError("Private file exceeds size limit")
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            data = stream.read(limit + 1)
        if len(data) > limit:
            raise ValueError("Private file exceeds size limit")
        return data
    finally:
        os.close(fd)


def _windows_local_path(path: Path) -> None:
    """Only ordinary local files on an ACL-capable volume. Never resolve a device or stream."""
    import ctypes
    from ctypes import wintypes

    if len(path.drive) != 2 or path.drive[1] != ":" or path.drive[0] not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz":
        raise ValueError("Windows storage requires an ordinary local drive path")
    for component in path.parts[1:]:
        reserved = (os.path.isreserved(component) if hasattr(os.path, "isreserved")
                    else Path(component).is_reserved())
        if component == ".." or ":" in component or component.endswith((" ", ".")) or reserved:
            raise ValueError("Device, stream and non-canonical paths are not valid private files")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    root = ctypes.c_wchar_p(path.anchor)
    volume_flags = wintypes.DWORD()
    # DRIVE_REMOVABLE / DRIVE_FIXED, FS_PERSISTENT_ACLS.
    if (kernel.GetDriveTypeW(root) not in (2, 3) or
            not kernel.GetVolumeInformationW(root, None, 0, None, None,
                                              ctypes.byref(volume_flags), None, 0)
            or not volume_flags.value & 0x8):
        raise ValueError("Windows storage requires a local volume with persistent ACLs")
    for part in (*reversed(path.parents), path):
        try:
            attributes = part.lstat().st_file_attributes
        except FileNotFoundError:
            break
        if attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("Reparse points are not valid private storage paths")


def _windows_private_acl(path: Path | None, *, fd: int | None = None, directory: bool = False) -> None:
    """Allow only the current user, Windows administrators and SYSTEM to access this object.

    A directory must also have file-inheritable entries so its SQLite sidecars get
    a restricted DACL. Unknown ACE types fail closed. No existing ACL is rewritten.
    """
    import ctypes
    from ctypes import wintypes
    import msvcrt

    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    ptr = ctypes.c_void_p
    ref = ctypes.byref

    def checked(ok):
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())

    def sid_text(sid):
        string = ptr()
        checked(adv.ConvertSidToStringSidW(sid, ref(string)))
        try:
            return ctypes.wstring_at(string)
        finally:
            kernel.LocalFree(string)

    token = wintypes.HANDLE()
    # TOKEN_QUERY on the current process. TokenUser starts with a SID pointer.
    checked(adv.OpenProcessToken(ptr(-1), 0x8, ref(token)))
    try:
        needed = wintypes.DWORD()
        adv.GetTokenInformation(token, 1, None, 0, ref(needed))
        if not needed.value:
            raise ctypes.WinError(ctypes.get_last_error())
        buf = ctypes.create_string_buffer(needed.value)
        checked(adv.GetTokenInformation(token, 1, buf, needed, ref(needed)))
        user = sid_text(ptr.from_buffer(buf))
    finally:
        kernel.CloseHandle(token)

    owner, dacl, descriptor = ptr(), ptr(), ptr()
    # SE_FILE_OBJECT, OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION.
    args = (1, 0x5, ref(owner), None, ref(dacl), None, ref(descriptor))
    if fd is not None:
        status = adv.GetSecurityInfo(wintypes.HANDLE(msvcrt.get_osfhandle(fd)), *args)
    elif path is not None:
        status = adv.GetNamedSecurityInfoW(ctypes.c_wchar_p(str(path)), *args)
    else:
        raise ValueError("A handle or path is required for Windows ACL verification")
    if status:
        raise ctypes.WinError(status)
    try:
        trusted = {user, "S-1-5-18", "S-1-5-32-544"}  # SYSTEM and BUILTIN Administrators
        if not owner.value or sid_text(owner) not in trusted or not dacl.value:
            raise ValueError("Windows storage requires a trusted owner and a non-NULL DACL")
        # OWNER RIGHTS refers to the verified owner. CREATOR OWNER is allowed only
        # as an inherit-only template; it resolves to the owner on a new file.
        trusted.add("S-1-3-4")
        # ACL_SIZE_INFORMATION is three DWORDs: AceCount, AclBytesInUse, AclBytesFree.
        size = (wintypes.DWORD * 3)()
        checked(adv.GetAclInformation(dacl, ref(size), ctypes.sizeof(size), 2))
        has_file_inheritance = False
        for index in range(size[0]):
            ace = ptr()
            checked(adv.GetAce(dacl, index, ref(ace)))
            ace_type, flags = ctypes.string_at(ace, 2)
            if ace_type == 1:  # ACCESS_DENIED_ACE can only restrict rights.
                continue
            if ace_type != 0:
                raise ValueError("Unsupported access entry in Windows storage DACL")
            # ACCESS_ALLOWED_ACE: 4-byte header, 4-byte mask, then the SID.
            trustee = sid_text(ptr(ace.value + 8))
            if trustee not in trusted and not (directory and trustee == "S-1-3-0" and flags & 0x08):
                raise ValueError("Windows storage DACL grants another principal access")
            has_file_inheritance |= bool(flags & 0x01)  # OBJECT_INHERIT_ACE
        if directory and not has_file_inheritance:
            raise ValueError("SQLite needs a private directory with file-inheritable permissions")
    finally:
        kernel.LocalFree(descriptor)
