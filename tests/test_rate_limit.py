import concurrent.futures
import sqlite3

import pytest

from guide.rate_limit import (
    VisitorRateLimit,
    resolve_visitor_ip,
    visitor_limit_message,
)


def test_visitor_rate_limit_is_persistent_and_concurrent_safe(tmp_path):
    db_path = tmp_path / 'budget.db'
    limiter = VisitorRateLimit(db_path, max_requests=4, window_seconds=86400, now=lambda: 1000)
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        decisions = list(pool.map(lambda _: limiter.consume('203.0.113.10'), range(12)))
    assert sum(decision.allowed for decision in decisions) == 4
    blocked = VisitorRateLimit(db_path, max_requests=4, window_seconds=86400, now=lambda: 1000).consume('203.0.113.10')
    assert not blocked.allowed
    assert blocked.remaining == 0
    assert blocked.retry_after == 86400


def test_visitor_rate_limit_isolates_visitors_and_hashes_ips(tmp_path):
    db_path = tmp_path / 'budget.db'
    limiter = VisitorRateLimit(db_path, max_requests=1, window_seconds=3600, salt='secret-salt', now=lambda: 5000)
    assert limiter.consume('203.0.113.1').allowed
    assert not limiter.consume('203.0.113.1').allowed
    assert limiter.consume('203.0.113.2').allowed

    with sqlite3.connect(db_path) as connection:
        stored = [row[0] for row in connection.execute('SELECT visitor_hash FROM visitor_requests')]
    assert len(stored) == 2
    assert all('203.0.113' not in item for item in stored)
    assert len(set(stored)) == 2


def test_visitor_rate_limit_resets_after_window_and_prunes_expired_rows(tmp_path):
    db_path = tmp_path / 'budget.db'
    clock = [1000]
    limiter = VisitorRateLimit(db_path, max_requests=2, window_seconds=60, now=lambda: clock[0])
    assert limiter.consume('198.51.100.5').remaining == 1
    clock[0] = 1020
    assert limiter.consume('198.51.100.5').remaining == 0
    clock[0] = 1030
    blocked = limiter.consume('198.51.100.5')
    assert not blocked.allowed
    assert blocked.retry_after == 30

    clock[0] = 1060
    allowed = limiter.consume('198.51.100.5')
    assert allowed.allowed
    assert allowed.remaining == 0

    clock[0] = 1200
    fresh = limiter.consume('198.51.100.5')
    assert fresh.allowed
    assert fresh.remaining == 1
    with sqlite3.connect(db_path) as connection:
        count = connection.execute('SELECT COUNT(*) FROM visitor_requests').fetchone()[0]
    assert count == 1


@pytest.mark.parametrize('client_host, header, trust, expected', [
    ('127.0.0.1', '203.0.113.9', True, '203.0.113.9'),
    ('::1', '2001:0db8:0000:0000:0000:0000:0000:0001', True, '2001:db8::1'),
    ('172.18.0.1', '203.0.113.9', True, '203.0.113.9'),
    ('::ffff:172.18.0.1', '203.0.113.9', True, '203.0.113.9'),
    ('10.0.0.5', '203.0.113.9', True, '203.0.113.9'),
    ('192.168.1.10', '203.0.113.9', True, '203.0.113.9'),
    ('fd00::1', '203.0.113.9', True, '203.0.113.9'),
    ('127.0.0.1', '203.0.113.9', False, '127.0.0.1'),
    ('172.18.0.1', '203.0.113.9', False, '172.18.0.1'),
    ('198.51.100.4', '203.0.113.9', True, '198.51.100.4'),
    ('8.8.8.8', '203.0.113.9', True, '8.8.8.8'),
    ('2001:db8::2', '203.0.113.9', True, '2001:db8::2'),
    ('127.0.0.1', 'not-an-ip', True, '127.0.0.1'),
    ('127.0.0.1', None, True, '127.0.0.1'),
    (None, '203.0.113.9', True, 'unknown'),
])
def test_resolve_visitor_ip_enforces_trusted_proxy_boundary(client_host, header, trust, expected):
    assert resolve_visitor_ip(client_host, header, trust) == expected


@pytest.mark.parametrize('max_requests, window_seconds, expected_fragment', [
    (10, 86400, '10 perguntas a cada 24 horas'),
    (1, 3600, '1 pergunta a cada 1 hora'),
    (5, 90, '5 perguntas neste período'),
])
def test_visitor_limit_message_formats_window(max_requests, window_seconds, expected_fragment):
    assert expected_fragment in visitor_limit_message(max_requests, window_seconds)


@pytest.mark.parametrize('max_requests, window_seconds', [(0, 60), (-1, 60), (1, 0), (1, -5)])
def test_visitor_rate_limit_rejects_non_positive_config(tmp_path, max_requests, window_seconds):
    with pytest.raises(ValueError):
        VisitorRateLimit(tmp_path / 'budget.db', max_requests=max_requests, window_seconds=window_seconds)
