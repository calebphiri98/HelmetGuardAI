"""Bounded, independent browser camera sessions. Tokens never appear in URLs."""
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from entry_check import EntryCheck


@dataclass
class CameraSession:
    last: float
    check: EntryCheck = field(default_factory=EntryCheck)
    lock: object = field(default_factory=threading.Lock)
    last_frame: float = -1e10
    last_incident: float = -1e10
    seq: int = 0


class BrowserSessions:
    TTL = 90
    MAX = 4
    MIN_INTERVAL = .4
    START_LIMIT = 12

    def __init__(self):
        self.sessions = {}
        self.lock = threading.Lock()
        self.starts = deque()

    def prune(self, t):
        for token, s in list(self.sessions.items()):
            if t-s.last > self.TTL and not s.lock.locked():
                del self.sessions[token]
        while self.starts and t-self.starts[0] >= 60:
            self.starts.popleft()

    def create(self):
        t = time.monotonic()
        with self.lock:
            self.prune(t)
            if len(self.sessions) >= self.MAX or len(self.starts) >= self.START_LIMIT:
                return None
            token = secrets.token_urlsafe(32)
            self.sessions[token] = CameraSession(t)
            self.starts.append(t)
            return token

    def acquire(self, token):
        t = time.monotonic()
        with self.lock:
            self.prune(t)
            s = self.sessions.get(token)
            if s is None or t-s.last > self.TTL:
                return None, 401
            if t-s.last_frame < self.MIN_INTERVAL or not s.lock.acquire(False):
                return None, 429
            s.last_frame = s.last = t
            return s, 200

    def finish(self, s):
        with self.lock:
            s.last = time.monotonic()
            s.lock.release()

    def stop(self, token):
        with self.lock:
            self.sessions.pop(token, None)

    def clear(self):
        with self.lock:
            self.sessions.clear()
            self.starts.clear()
