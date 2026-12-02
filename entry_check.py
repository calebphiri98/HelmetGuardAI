"""Asymmetric single-person entry advisory; not a physical access controller."""
from collections import deque


class EntryCheck:
    MIN_FRAMES = 3
    MIN_SECONDS = 1.0
    DENY_FRAMES = 2
    DENY_MIN_SECONDS = .25
    DENY_WINDOW = 3.0
    DENY_HOLD = 4.0
    CLEAR_SECONDS = 2.5
    MAX_GAP = 3.0

    def __init__(self):
        self.reset()

    def reset(self):
        self.state = 'waiting'
        self.candidate = None
        self.since = None
        self.frames = 0
        self.last = None
        self.clear_since = None
        self.announced = None
        self.event = 0
        self.event_kind = None
        self.event_time = None
        self.head_hits = deque()
        self.deny_until = None

    @staticmethod
    def classify(result, shape):
        detections = result.get('detections', [])
        if not detections:
            return 'waiting'
        if len(detections) != 1:
            return 'uncertain'
        d = detections[0]
        h, w = shape[:2]
        x1, y1, x2, y2 = d['box']
        cx, cy = (x1+x2)/2/w, (y1+y2)/2/h
        if not (.25 <= cx <= .75 and .10 <= cy <= .85 and
                x2-x1 >= .08*w and y2-y1 >= .08*h):
            return 'uncertain'
        return {0: 'denied', 1: 'allowed'}.get(d['class'], 'uncertain')

    def clear_candidate(self):
        self.candidate = self.since = None
        self.frames = 0

    def confirm(self, kind, t):
        self.state = kind
        if self.announced == kind:
            return False
        self.announced = kind
        self.event += 1
        self.event_kind, self.event_time = kind, t
        return True

    def update(self, result, shape, t):
        if self.last is not None and t-self.last > self.MAX_GAP:
            self.clear_candidate()
            self.head_hits.clear()
            self.clear_since = self.deny_until = None
        self.last = t
        kind = self.classify(result, shape)
        while self.head_hits and t-self.head_hits[0] > self.DENY_WINDOW:
            self.head_hits.popleft()
        if kind == 'waiting':
            if self.clear_since is None:
                self.clear_since = t
        else:
            self.clear_since = None
        # Allow only consecutive, clear, centred helmet detections. A single
        # conflicting, missing or ambiguous frame immediately removes approval.
        if kind == 'allowed':
            if self.candidate != kind:
                self.candidate, self.since, self.frames = kind, t, 1
            else:
                self.frames += 1
            if self.frames >= self.MIN_FRAMES and t-self.since + 1e-9 >= self.MIN_SECONDS:
                self.head_hits.clear()
                self.deny_until = None
                return self.confirm('allowed', t)
        else:
            self.clear_candidate()
        # A bare head needs two distinct observations within a short window,
        # not an uninterrupted sequence. Never turn uncertainty into approval.
        if kind == 'denied':
            if not self.head_hits or t > self.head_hits[-1]:
                self.head_hits.append(t)
            if (len(self.head_hits) >= self.DENY_FRAMES and
                    t-self.head_hits[0] >= self.DENY_MIN_SECONDS):
                self.deny_until = t+self.DENY_HOLD
                return self.confirm('denied', t)
        # Hold the most recent denial through brief detector dropouts so the
        # worker gets a useful result. Do not hold a green result this way.
        if self.deny_until is not None and t < self.deny_until:
            self.state = 'denied'
            return False
        if self.clear_since is not None and t-self.clear_since >= self.CLEAR_SECONDS:
            self.announced = None
            self.head_hits.clear()
            self.deny_until = None
            self.state = 'waiting'
        elif kind == 'uncertain':
            self.state = 'uncertain'
        elif kind in ('allowed', 'denied') or self.head_hits:
            self.state = 'checking'
        else:
            self.state = 'waiting'
        return False

    def snapshot(self, t):
        fresh = self.last is not None and t-self.last <= self.MAX_GAP
        return {'decision': self.state if fresh else 'waiting',
                'event': self.event, 'event_kind': self.event_kind,
                'event_age': None if self.event_time is None else max(0, t-self.event_time),
                'fresh': fresh}
