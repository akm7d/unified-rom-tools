"""One window per app: starting an app that's already open (from the menu, a shortcut, or the app switcher at the top)
brings the open window to the front instead of opening a second one.

Each app listens on a socket in the user's private runtime folder (Linux) or a named pipe (Windows), named after the
app and the settings folder in use, so two separate portable builds stay separate. Only fixed short messages are
exchanged (never pickled objects), after multiprocessing's authentication handshake.
"""

from __future__ import annotations

import getpass
import hashlib
import os
import tempfile
import threading
from multiprocessing.connection import AuthenticationError, Client, Listener

from PySide6.QtCore import QObject, Signal

from ..compat import IS_WIN, file_lock
from ..config import DATA_DIR

SHOW, OK = b"show", b"ok"


def _key(module: str) -> str:
    try:
        user = getpass.getuser()
    except (OSError, KeyError):
        user = "user"
    where = hashlib.sha1(os.path.realpath(DATA_DIR).encode("utf-8", "replace")).hexdigest()[:12]
    return f"romtools-{hashlib.sha1(user.encode()).hexdigest()[:8]}-{where}-{module}"


def _address(module: str) -> tuple[str, str]:
    if IS_WIN:
        return "\\\\.\\pipe\\" + _key(module), "AF_PIPE"
    base = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
    return os.path.join(base, _key(module) + ".sock"), "AF_UNIX"


def activate(module: str, timeout: float = 3.0) -> bool:
    """Ask an open window of this app to come to the front. True if one answered."""
    addr, family = _address(module)
    try:
        with Client(addr, family, authkey=_key(module).encode()) as conn:
            conn.send_bytes(SHOW)
            return conn.poll(timeout) and conn.recv_bytes(16) == OK
    except (OSError, EOFError, AuthenticationError):
        return False


class _Bridge(QObject):
    show = Signal()          # emitted from the listening thread, delivered in the GUI thread


class Claim:
    """This process is the app's one window. serve() starts answering the others."""

    def __init__(self, module: str, listener: Listener | None):
        self.module, self.listener = module, listener
        self._bridge = self.window = None

    def serve(self, window) -> None:
        if self.listener is None:
            return
        self.window = window
        window._instance = self             # the updater closes it before starting the new version
        self._bridge = _Bridge()
        self._bridge.show.connect(lambda: bring_to_front(window))
        threading.Thread(target=self._loop, name=f"instance-{self.module}", daemon=True).start()

    def _loop(self) -> None:
        while True:
            try:
                conn = self.listener.accept()
            except (AuthenticationError, EOFError):
                continue                        # someone else's knock: ignore it
            except OSError:
                return                          # closed: the app is quitting
            try:
                with conn:
                    if conn.poll(3) and conn.recv_bytes(16) == SHOW:
                        if not self.window.isVisible():     # closed, finishing background work: not this one
                            conn.send_bytes(b"gone")
                            continue
                        self._bridge.show.emit()
                        conn.send_bytes(OK)
            except (OSError, EOFError):
                pass

    def close(self) -> None:
        if self.listener is not None:
            try:
                self.listener.close()           # also removes the socket file
            except OSError:
                pass
            self.listener = None


def claim(module: str) -> Claim | None:
    """None if the app is open already (its window was asked to come to the front: this process should quit).
    Otherwise this process is the one; if listening isn't possible, the app still runs, just without this."""
    with file_lock(DATA_DIR / f"instance-{module}"):
        if activate(module):
            return None
        addr, family = _address(module)
        if family == "AF_UNIX":
            try:
                os.unlink(addr)                 # left over from a crash: nobody answered on it
            except OSError:
                pass
        try:
            return Claim(module, Listener(addr, family, authkey=_key(module).encode()))
        except OSError:
            return Claim(module, None)


def bring_to_front(window) -> None:
    if window.isMinimized():
        window.showNormal()
    window.show()
    window.raise_()
    window.activateWindow()
