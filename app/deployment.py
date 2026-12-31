"""Minimum deployment guards for a single-instance, reverse-proxied pilot."""
import os
import threading
import time
from collections import OrderedDict, deque


def production():
    return os.getenv('APP_ENV', 'development') == 'production'


def validate_environment():
    if not production():
        return
    secret = os.getenv('JWT_SECRET', '')
    if len(secret) < 48 or any(s in secret.lower() for s in ('replace', 'example', 'changeme')):
        raise RuntimeError('生产模式需要至少48字符的独立随机 JWT_SECRET')
    if not os.getenv('CONFIG_ENCRYPTION_KEY'):
        raise RuntimeError('生产模式必须显式提供并备份 CONFIG_ENCRYPTION_KEY；已有数据须使用原密钥')
    if not os.getenv('ALLOWED_HOSTS', '').strip() or '*' in os.getenv('ALLOWED_HOSTS', ''):
        raise RuntimeError('生产模式必须指定 ALLOWED_HOSTS，不能使用通配符')


class LoginLimiter:
    """Bounded single-worker limiter. Proxy-level limits remain necessary."""
    def __init__(self, limit=10, window=60):
        self.limit, self.window = limit, window
        self.peers = OrderedDict()
        self.lock = threading.Lock()

    def allow(self, peer):
        current = time.monotonic()
        with self.lock:
            hits = self.peers.pop(peer, deque())
            while hits and hits[0] <= current - self.window:
                hits.popleft()
            allowed = len(hits) < self.limit
            if allowed:
                hits.append(current)
            self.peers[peer] = hits
            while len(self.peers) > 4096:
                self.peers.popitem(last=False)
            return allowed


login_limiter = LoginLimiter()
