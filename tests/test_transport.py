import asyncio
import json
import time
from unittest.mock import AsyncMock

import pytest

from cloudmic.config import Settings
from cloudmic.transport import Backend


def room(relay):
    return {
        'code': 'ABCDEFGH', 'hostKey': 'a' * 64, 'relay': relay,
        'expiresAt': time.time() * 1000 + 60000, 'pairExpiresAt': time.time() * 1000 + 30000,
        'pairUrl': relay + '/#code=ABCDEFGH',
    }


class Socket:
    def __init__(self, backend, last=False):
        self.backend = backend
        self.last = last
        self.sent = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def send(self, message):
        self.sent.append(json.loads(message))

    async def recv(self):
        return json.dumps({'type': 'ready', 'protocol': 2})

    async def close(self):
        pass

    async def __aiter__(self):
        yield json.dumps({'type': 'peers', 'phones': 1})
        if self.last:
            self.backend.closing = True


@pytest.mark.asyncio
async def test_reader_disconnect_reconnects_and_cancels_writer(monkeypatch):
    backend = Backend(Settings(), play=lambda *args: None)
    connections = []

    async def create_room(client, relay):
        backend.room = room(relay)

    def connect(*args, **kwargs):
        ws = Socket(backend, last=bool(connections))
        connections.append(ws)
        return ws

    backend.create_room = AsyncMock(side_effect=create_room)
    monkeypatch.setattr('cloudmic.transport.websockets.connect', connect)
    await asyncio.wait_for(backend.run(), 3)
    assert len(connections) == 2
    assert all(ws.sent[0]['role'] == 'host' for ws in connections)
    backend.create_room.assert_awaited_once()
    assert not backend.connected
    assert not any('Backend.writer' in task.get_coro().__qualname__
                   for task in asyncio.all_tasks() if task is not asyncio.current_task())
    events = list(backend.events.queue)
    assert sum(event['type'] == 'room' for event in events) == 1
    offline_index = next(i for i, event in enumerate(events) if event.get('state') == 'off')
    assert events[offline_index + 1]['type'] == 'connection'


@pytest.mark.asyncio
async def test_relay_retries_using_proxy_after_direct_timeout(monkeypatch):
    backend = Backend(Settings(), play=lambda *args: None)
    routes = []

    async def create_room(client, relay):
        routes.append(client.trust_env)
        if not client.trust_env:
            raise TimeoutError
        backend.room = room(relay)

    def connect(*args, proxy, **kwargs):
        assert proxy is True
        return Socket(backend, last=True)

    backend.create_room = create_room
    monkeypatch.setattr('cloudmic.transport.relay_has_proxy', lambda relay: True)
    monkeypatch.setattr('cloudmic.transport.websockets.connect', connect)
    await asyncio.wait_for(backend.run(), 2)
    assert routes == [False, True]
    events = list(backend.events.queue)
    assert any('改用系统代理' in event.get('message', '') for event in events)
    assert next(i for i, event in enumerate(events) if event['type'] == 'room') > next(
        i for i, event in enumerate(events) if event.get('state') == 'on')


def test_tls_diagnostic_distinguishes_host_and_trust_errors():
    import ssl
    from cloudmic.transport import describe_failure, relay_tls_context

    context = relay_tls_context()
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
    assert context.cert_store_stats()['x509_ca'] > 0
    mismatch = ssl.SSLCertVerificationError(1, 'verification failed')
    mismatch.verify_code = 62
    assert '域名不匹配' in describe_failure(mismatch)
    mismatch.verify_code = 20
    assert '签发机构' in describe_failure(mismatch)
