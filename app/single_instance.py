"""One VN Reader at a time.

Two copies running together each keep their own settings in memory and save them every
few seconds: the last one to save wins, so whatever the other one learned (a game's
folder, new characters, play time) is lost. A second start therefore only brings the
open window to the front and quits, before it has read or written anything.

Windows: a named mutex says whether another copy is running (checked before the
settings are loaded); a local socket asks that copy to show its window. A restart (after
restoring a backup) waits for the old copy to close instead.
"""
from __future__ import annotations

import os
import time

MUTEX = "Local\\VNReader.SingleInstance"
SOCKET = "VNReader.Show"
RESTART_ENV = "VNR_RESTARTED"
_ERROR_ALREADY_EXISTS = 183
_handle = None                       # kept for the life of the process


def _take() -> bool:
    """True when this is the only copy (it now holds the mutex)."""
    global _handle
    if os.name != "nt":
        return True
    import ctypes
    k32 = ctypes.windll.kernel32
    k32.CreateMutexW.restype = ctypes.c_void_p
    h = k32.CreateMutexW(None, False, MUTEX)
    if not h:
        return True                  # can't tell: never block the app from starting
    if k32.GetLastError() == _ERROR_ALREADY_EXISTS:
        k32.CloseHandle(ctypes.c_void_p(h))
        return False
    _handle = h
    return True


def acquire(wait: float | None = None) -> bool:
    """Become the running copy. A restart waits up to `wait` seconds (default: 20 when
    started by a restart, else 0) for the old copy to close."""
    if wait is None:
        wait = 20.0 if os.environ.pop(RESTART_ENV, "") else 0.0
    end = time.monotonic() + wait
    while True:
        if _take():
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(0.3)


def show_running() -> bool:
    """Ask the running copy to bring its window to the front (needs a QApplication)."""
    from PySide6.QtNetwork import QLocalSocket
    s = QLocalSocket()
    s.connectToServer(SOCKET)
    if not s.waitForConnected(1500):
        return False
    s.write(b"show\n")
    s.flush()
    s.waitForBytesWritten(1000)
    s.disconnectFromServer()
    return True


def listen(on_show) -> object | None:
    """In the running copy: call on_show() when another start asks for the window."""
    from PySide6.QtNetwork import QLocalServer
    QLocalServer.removeServer(SOCKET)            # a stale one from a crash
    srv = QLocalServer()
    if not srv.listen(SOCKET):
        return None

    def got():
        while srv.hasPendingConnections():
            c = srv.nextPendingConnection()
            c.readyRead.connect(c.readAll)
            c.disconnected.connect(c.deleteLater)
            try:
                on_show()
            except Exception:
                pass
    srv.newConnection.connect(got)
    return srv


def release() -> None:
    """Let go of the mutex (tests; the OS also frees it when the process ends)."""
    global _handle
    if _handle is not None and os.name == "nt":
        import ctypes
        ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(_handle))
    _handle = None
