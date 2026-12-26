"""Drain current private turns before applying a mode change; group work never waits."""
from contextlib import contextmanager
from functools import wraps
import os
import threading
import time

from .config import is_group_chat


class PrivateMode:
    def __init__(self, enabled=False, store=None):
        self.enabled = bool(enabled)
        self.requested = self.enabled
        self.switching = False
        self.active = 0
        self._condition = threading.Condition(threading.RLock())
        self._local = threading.local()
        self.store = store
        self._publish()

    def _publish(self):
        if self.store is not None:
            self.store.set_state('private_mode', {'effective': self.enabled, 'requested': self.requested,
                                 'switching': self.switching, 'active': self.active,
                                 'at': time.time(), 'pid': os.getpid()})

    def blocks_ai(self, chat):
        return not is_group_chat(chat) and (self.enabled or self.switching)

    @contextmanager
    def task(self, chat, *, wait=False, ai=False):
        if is_group_chat(chat) or getattr(self._local, 'depth', 0):
            yield True
            return
        admitted = False
        with self._condition:
            if wait:
                self._condition.wait_for(lambda: not self.switching)
            if not self.switching and not (ai and self.enabled):
                admitted = True
                self.active += 1
                self._local.depth = 1
        try:
            yield admitted
        finally:
            if admitted:
                with self._condition:
                    self._local.depth = 0
                    self.active -= 1
                    self._condition.notify_all()

    def switch(self, enabled, apply):
        with self._condition:
            self.requested = bool(enabled)
            self.switching = True
            self._publish()
            try:
                self._condition.wait_for(lambda: self.active == 0)
                apply()
                self.enabled = self.requested
            finally:
                self.switching = False
                self.requested = self.enabled
                self._publish()
                self._condition.notify_all()


def private_ai_task(fn):
    """Optional shared drain lease for scheduled/memory work; tests and offline tools need no controller."""
    @wraps(fn)
    def wrapped(self, chat, *args, **kwargs):
        mode = getattr(self, 'private_mode', None)
        if mode is None:
            return fn(self, chat, *args, **kwargs)
        with mode.task(chat.get('chat', '') if isinstance(chat, dict) else chat, ai=True) as admitted:
            if not admitted:
                return {'skipped': 'private_mode'}
            return fn(self, chat, *args, **kwargs)
    return wrapped
