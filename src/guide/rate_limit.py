from dataclasses import dataclass
import hashlib
import hmac
import ipaddress
from pathlib import Path
import sqlite3
import time


DEFAULT_SALT = 'middle-earth-guide-visitor-v1'
TRUSTED_PROXY_NETWORKS = (
    ipaddress.ip_network('127.0.0.0/8'),
    ipaddress.ip_network('::1/128'),
    ipaddress.ip_network('10.0.0.0/8'),
    ipaddress.ip_network('172.16.0.0/12'),
    ipaddress.ip_network('192.168.0.0/16'),
    ipaddress.ip_network('fc00::/7'),
)


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    remaining: int
    retry_after: int


def is_trusted_proxy(host: str) -> bool:
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return any(address in network for network in TRUSTED_PROXY_NETWORKS)


def normalize_ip(value: str) -> str | None:
    try:
        return str(ipaddress.ip_address(value.strip()))
    except ValueError:
        return None


def resolve_visitor_ip(client_host: str | None, cf_connecting_ip: str | None,
                       trust_cloudflare_header: bool) -> str:
    host = (client_host or '').strip()
    if trust_cloudflare_header and is_trusted_proxy(host) and cf_connecting_ip:
        forwarded = normalize_ip(cf_connecting_ip)
        if forwarded is not None:
            return forwarded
    if host:
        return normalize_ip(host) or host
    return 'unknown'


def hash_visitor(visitor_ip: str, salt: str = '') -> str:
    key = (salt or DEFAULT_SALT).encode('utf-8')
    return hmac.new(key, visitor_ip.encode('utf-8'), hashlib.sha256).hexdigest()


def visitor_limit_message(max_requests: int, window_seconds: int) -> str:
    question_unit = 'pergunta' if max_requests == 1 else 'perguntas'
    if window_seconds % 3600 == 0:
        hours = window_seconds // 3600
        hour_unit = 'hora' if hours == 1 else 'horas'
        return f'Você atingiu o limite de {max_requests} {question_unit} a cada {hours} {hour_unit}. Tente novamente mais tarde.'
    return f'Você atingiu o limite de {max_requests} {question_unit} neste período. Tente novamente mais tarde.'


class VisitorRateLimit:
    def __init__(self, path, max_requests: int, window_seconds: int = 86400, *,
                 salt: str = '', now=time.time):
        if max_requests < 1:
            raise ValueError('Visitor rate limit must allow at least one request')
        if window_seconds < 1:
            raise ValueError('Visitor rate limit window must be at least one second')
        self.path = Path(path)
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.salt = salt
        self._now = now
        with sqlite3.connect(self.path) as connection:
            connection.execute(
                'CREATE TABLE IF NOT EXISTS visitor_requests ('
                'id INTEGER PRIMARY KEY, '
                'visitor_hash TEXT NOT NULL, '
                'created_at INTEGER NOT NULL)'
            )
            connection.execute(
                'CREATE INDEX IF NOT EXISTS idx_visitor_requests_lookup '
                'ON visitor_requests (visitor_hash, created_at)'
            )

    def consume(self, visitor_ip: str) -> RateLimitDecision:
        digest = hash_visitor(visitor_ip, self.salt)
        current = int(self._now())
        cutoff = current - self.window_seconds
        with sqlite3.connect(self.path, timeout=10, isolation_level=None) as connection:
            connection.execute('BEGIN IMMEDIATE')
            connection.execute('DELETE FROM visitor_requests WHERE created_at <= ?', (cutoff,))
            used, oldest = connection.execute(
                'SELECT COUNT(*), MIN(created_at) FROM visitor_requests '
                'WHERE visitor_hash = ? AND created_at > ?',
                (digest, cutoff),
            ).fetchone()
            if used >= self.max_requests:
                retry_after = max(1, (oldest + self.window_seconds) - current)
                connection.rollback()
                return RateLimitDecision(allowed=False, remaining=0, retry_after=retry_after)
            connection.execute(
                'INSERT INTO visitor_requests (visitor_hash, created_at) VALUES (?, ?)',
                (digest, current),
            )
            connection.commit()
            return RateLimitDecision(allowed=True, remaining=self.max_requests - used - 1, retry_after=0)
