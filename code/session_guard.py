"""In-process UI-session ownership; never hold this mutex during camera I/O."""
import threading
import time

BUSY_ERROR = "Perangkat sedang digunakan. Tunggu sesi selesai."


class SessionGuard:
    def __init__(self, lease_seconds=60, clock=time.monotonic):
        self._lock = threading.RLock()
        self._owner = None
        self._clock = clock
        self._lease_seconds = lease_seconds
        self._deadline = 0
        self._worker = None
        self._release_pending = False

    def _expire(self):
        if self._worker is None and self._owner is not None and self._clock() >= self._deadline:
            self._owner = None

    def owns(self, token):
        """Periksa kepemilikan tanpa memperpanjang masa sewa."""
        with self._lock:
            self._expire()
            return bool(token) and token == self._owner

    def claim(self, token):
        with self._lock:
            self._expire()
            if not isinstance(token, str) or not token or self._owner not in (None, token):
                return False
            self._owner = token
            self._deadline = self._clock() + self._lease_seconds
            return True

    def heartbeat(self, token):
        with self._lock:
            self._expire()
            if not token or token != self._owner:
                return False
            self._deadline = self._clock() + self._lease_seconds
            return True

    def release(self, token):
        with self._lock:
            self._expire()
            if not token or token != self._owner:
                return False
            if self._worker is not None:
                self._release_pending = True
            else:
                self._owner = None
            return True

    def begin(self, token):
        """Pin before spawning/running work. None denotes legacy tokenless use."""
        with self._lock:
            self._expire()
            if self._worker is not None:
                return None
            if token is None and self._owner is None:
                self._owner = object()  # unguessable temporary legacy owner
            elif not isinstance(token, str) or not token or token != self._owner:
                return None
            self._worker = object()
            return self._worker

    def finish(self, worker, release=True):
        with self._lock:
            if worker is not self._worker or worker is None:
                return
            self._worker = None
            if release or self._release_pending or not isinstance(self._owner, str):
                self._owner = None
            else:
                self._deadline = self._clock() + self._lease_seconds
            self._release_pending = False
