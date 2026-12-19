"""Windows-only deletion of a verified helper through its open file handle."""
from contextlib import ExitStack, contextmanager
import ctypes
from ctypes import wintypes
import hashlib
import os
import stat


class _FileInfo(ctypes.Structure):
    _fields_ = [("attributes", wintypes.DWORD), ("created", wintypes.FILETIME),
                ("accessed", wintypes.FILETIME), ("written", wintypes.FILETIME),
                ("volume", wintypes.DWORD), ("size_high", wintypes.DWORD),
                ("size_low", wintypes.DWORD), ("links", wintypes.DWORD),
                ("index_high", wintypes.DWORD), ("index_low", wintypes.DWORD)]


class FileDisposal:
    def __init__(self):
        import msvcrt
        self.msvcrt = msvcrt
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.open = kernel.CreateFileW
        self.open.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                              wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
        self.open.restype = wintypes.HANDLE
        self.info = kernel.GetFileInformationByHandle
        self.info.argtypes = (wintypes.HANDLE, ctypes.POINTER(_FileInfo))
        self.info.restype = wintypes.BOOL
        self.close = kernel.CloseHandle
        self.close.argtypes = (wintypes.HANDLE,)
        self.close.restype = wintypes.BOOL
        self.dispose = kernel.SetFileInformationByHandle
        self.dispose.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
        self.dispose.restype = wintypes.BOOL

    def _open(self, path, *, directory):
        # A real read request participates in sharing checks. Deny write and
        # delete sharing to pin the path and prevent reparse changes.
        access = 1 if directory else 0x80010000  # FILE_LIST_DIRECTORY or GENERIC_READ | DELETE
        share = 1  # FILE_SHARE_READ
        flags = 0x00200000  # FILE_FLAG_OPEN_REPARSE_POINT
        if directory:
            flags |= 0x02000000  # FILE_FLAG_BACKUP_SEMANTICS
        handle = self.open(str(path), access, share, None, 3, flags, None)  # OPEN_EXISTING
        if handle == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            info = _FileInfo()
            if not self.info(handle, ctypes.byref(info)):
                raise ctypes.WinError(ctypes.get_last_error())
            if (info.attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    or bool(info.attributes & stat.FILE_ATTRIBUTE_DIRECTORY) != directory
                    or (not directory and info.links != 1)):
                raise OSError("Not a plain update path")
            return handle
        except BaseException:
            self.close(handle)
            raise

    @contextmanager
    def _pinned_directory(self, directory):
        handle = self._open(directory, directory=True)
        try:
            yield
        finally:
            self.close(handle)

    @contextmanager
    def pin(self, directory):
        with ExitStack() as stack:
            for path in (*reversed(directory.parents), directory):
                stack.callback(self.close, self._open(path, directory=True))
            yield

    def remove_verified(self, path, expected, unchanged):
        handle = self._open(path, directory=False)
        try:
            fd = self.msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
        except BaseException:
            self.close(handle)
            raise
        # The stream owns the native handle. Hash and mark exactly this file.
        with os.fdopen(fd, "rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() not in expected or not unchanged():
                return False
            delete = wintypes.BOOL(True)
            if not self.dispose(handle, 4, ctypes.byref(delete), ctypes.sizeof(delete)):
                raise ctypes.WinError(ctypes.get_last_error())  # FileDispositionInfo
        return True
