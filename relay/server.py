"""CloudMic protocol 2 relay. Run one process behind the CloudMic virtual host."""
import argparse
import asyncio
from collections import defaultdict, deque
from dataclasses import dataclass, field
import hashlib
import hmac
import json
from pathlib import Path
import re
import secrets
import time

from aiohttp import WSMsgType, web

ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
ROOM_SECONDS = 86400
PAIR_SECONDS = 600
PUBLIC = Path(__file__).with_name('public')
SECURITY_HEADERS = {
    'Cache-Control': 'no-store',
    'Content-Security-Policy': "default-src 'self'; connect-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
    'Permissions-Policy': 'camera=(), microphone=(), geolocation=()',
    'Referrer-Policy': 'no-referrer',
    'X-Content-Type-Options': 'nosniff',
}


def now_ms():
    return int(time.time() * 1000)


def digest(key):
    return hashlib.sha256(key.encode()).digest()


@dataclass(eq=False)
class Peer:
    ws: web.WebSocketResponse
    role: str
    key: bytes
    messages: deque = field(default_factory=deque)


@dataclass
class Room:
    host_key: bytes
    expires: int
    pair_expires: int
    phone_keys: set = field(default_factory=set)
    peers: set = field(default_factory=set)
    sockets: set = field(default_factory=set)


class Relay:
    def __init__(self, origin, behind_proxy):
        self.origin = origin
        self.behind_proxy = behind_proxy
        self.rooms = {}
        self.limits = defaultdict(deque)

    def check_limit(self, request, action, maximum):
        # An isolated loopback listener accepts this header only from its own vhost.
        ip = request.headers.get('X-Real-IP') if self.behind_proxy else request.remote
        token = (ip, action)
        if token not in self.limits and len(self.limits) >= 16384:
            raise web.HTTPServiceUnavailable()
        attempts = self.limits[token]
        now = time.monotonic()
        while attempts and attempts[0] <= now - 60:
            attempts.popleft()
        if len(attempts) >= maximum:
            raise web.HTTPTooManyRequests()
        attempts.append(now)

    async def http(self, request):
        path = request.path
        if path == '/health' and request.method == 'GET':
            return web.json_response({'ok': True, 'version': '2.1.0', 'protocol': 2})
        if path == '/api/rooms' and request.method == 'POST':
            self.check_limit(request, 'create', 6)
            if len(self.rooms) >= 4096:
                raise web.HTTPServiceUnavailable()
            while True:
                code = ''.join(secrets.choice(ALPHABET) for _ in range(8))
                if code not in self.rooms:
                    break
            key = secrets.token_hex(32)
            now = now_ms()
            room = Room(digest(key), now + ROOM_SECONDS * 1000, now + PAIR_SECONDS * 1000)
            self.rooms[code] = room
            return web.json_response({
                'code': code, 'hostKey': key, 'pairUrl': self.origin + '/#code=' + code,
                'expiresAt': room.expires, 'pairExpiresAt': room.pair_expires, 'protocol': 2,
            })
        if path == '/api/pair' and request.method == 'POST':
            self.check_limit(request, path, 20)
            body = await request.json()
            code = body.get('code', '') if isinstance(body, dict) else ''
            if not isinstance(code, str):
                raise web.HTTPBadRequest()
            code = re.sub(r'[\s-]', '', code).upper()
            if not re.fullmatch(r'[A-HJ-NP-Z2-9]{8}', code):
                return web.json_response({'error': '请输入 8 位配对码'}, status=400)
            room = self.rooms.get(code)
            if not room or room.expires <= now_ms():
                return web.json_response({'error': '配对码已失效，请在电脑端刷新'}, status=404)
            if room.pair_expires <= now_ms():
                return web.json_response({'error': '配对码已过期，请在电脑端刷新'}, status=410)
            if len(room.phone_keys) >= 4:
                return web.json_response({'error': '最多配对 4 台手机，请在电脑端刷新配对'}, status=409)
            key = secrets.token_hex(32)
            room.phone_keys.add(digest(key))
            return web.json_response({'phoneKey': key, 'expiresAt': room.expires, 'protocol': 2})
        if path == '/ws' and request.method == 'GET':
            return await self.websocket(request)
        assets = {'/': 'index.html', '/app.js': 'app.js', '/style.css': 'style.css', '/mark.svg': 'mark.svg'}
        if path in assets and request.method in ('GET', 'HEAD'):
            return web.FileResponse(PUBLIC / assets[path])
        raise web.HTTPNotFound()

    async def send(self, ws, obj):
        try:
            await asyncio.wait_for(ws.send_json(obj), 2)
        except (ConnectionError, TimeoutError, RuntimeError):
            await ws.close(code=1011)

    async def peers(self, room):
        peers = list(room.peers)
        if peers:
            count = sum(peer.role == 'phone' for peer in peers)
            message = {'type': 'peers', 'online': count != len(peers), 'phones': count}
            await asyncio.gather(*(self.send(peer.ws, message) for peer in peers))

    async def revoke(self, code, room):
        if self.rooms.get(code) is room:
            del self.rooms[code]
        await asyncio.gather(*(ws.close(code=4001) for ws in list(room.sockets)))

    async def websocket(self, request):
        self.check_limit(request, 'ws', 40)
        code = request.query.get('room', '')
        room = self.rooms.get(code)
        if not room or room.expires <= now_ms():
            raise web.HTTPNotFound()
        if len(room.sockets) >= 10:
            raise web.HTTPTooManyRequests()
        ws = web.WebSocketResponse(max_msg_size=8192, heartbeat=30, timeout=3, compress=False)
        room.sockets.add(ws)
        peer = None
        try:
            await ws.prepare(request)
            msg = await ws.receive(timeout=10)
            auth = json.loads(msg.data) if msg.type == WSMsgType.TEXT else {}
            if not isinstance(auth, dict):
                auth = {}
            key = auth.get('key')
            role = auth.get('role')
            hashed = digest(key) if isinstance(key, str) and len(key) == 64 else b''
            valid = (role == 'host' and hmac.compare_digest(hashed, room.host_key)
                     or role == 'phone' and hashed in room.phone_keys)
            if auth.get('type') != 'auth' or not valid or self.rooms.get(code) is not room:
                await ws.close(code=4003)
                return ws
            previous = next((item for item in room.peers if item.key == hashed), None)
            if previous:
                room.peers.remove(previous)
            peer = Peer(ws, role, hashed)
            room.peers.add(peer)
            if previous:
                await previous.ws.close(code=4000)
            await self.send(ws, {'type': 'ready', 'protocol': 2})
            await self.peers(room)
            async for msg in ws:
                if peer not in room.peers or self.rooms.get(code) is not room:
                    break
                if msg.type != WSMsgType.TEXT:
                    await ws.close(code=1003)
                    break
                now = time.monotonic()
                while peer.messages and peer.messages[0] <= now - 10:
                    peer.messages.popleft()
                if len(peer.messages) >= 100:
                    await ws.close(code=4008)
                    break
                peer.messages.append(now)
                if msg.data == 'ping':
                    await ws.send_str('pong')
                    continue
                await self.message(room, code, peer, msg.data)
        except (TimeoutError, ValueError, UnicodeError):
            if ws.prepared:
                await ws.close(code=4003)
        finally:
            room.sockets.discard(ws)
            if peer in room.peers:
                room.peers.remove(peer)
                await self.peers(room)
        return ws

    async def message(self, room, code, peer, raw):
        try:
            obj = json.loads(raw)
        except ValueError:
            obj = None
        if not isinstance(obj, dict):
            await self.send(peer.ws, {'type': 'error', 'detail': '消息格式错误'})
            return
        kind = obj.get('type')
        mid = obj.get('id')
        valid_id = isinstance(mid, str) and re.fullmatch(r'[A-Za-z0-9-]{8,64}', mid)
        if peer.role == 'phone':
            text = obj.get('text')
            if kind == 'stop':
                message = {'type': 'stop'}
            elif (kind == 'say' and valid_id and isinstance(text, str) and text.strip()
                  and len(text.encode('utf-16-le', errors='surrogatepass')) // 2 <= 500):
                message = {'type': 'say', 'id': mid, 'text': text.strip(), 'sender': peer.key.hex()[:16]}
            else:
                await self.send(peer.ws, {'type': 'error', 'detail': '消息无效或超过 500 字'})
                return
            host = next((p for p in room.peers if p.role == 'host'), None)
            if host:
                await self.send(host.ws, message)
            elif valid_id:
                await self.send(peer.ws, {'type': 'status', 'id': mid, 'state': 'failed', 'detail': '电脑端离线'})
        elif kind == 'revoke':
            await self.revoke(code, room)
        elif kind == 'status' and valid_id:
            state = obj.get('state')
            if state in ('queued', 'synthesizing', 'playing', 'done', 'failed', 'cancelled'):
                ms = obj.get('ms')
                message = {'type': 'status', 'id': mid, 'state': state,
                           'detail': str(obj.get('detail') or '')[:200],
                           'ms': ms if type(ms) is int and 0 <= ms <= 3600000 else 0}
                await asyncio.gather(*(self.send(p.ws, message) for p in room.peers if p.role == 'phone'))

    async def cleanup(self, app):
        async def sweep():
            while True:
                await asyncio.sleep(5)
                # This also stops the relay when its dedicated website directory is removed.
                if not (PUBLIC / 'index.html').is_file():
                    raise web.GracefulExit(0)
                now = time.monotonic()
                for token, attempts in list(self.limits.items()):
                    if not attempts or attempts[-1] <= now - 60:
                        del self.limits[token]
                for code, room in list(self.rooms.items()):
                    if room.expires <= now_ms():
                        await self.revoke(code, room)

        task = asyncio.create_task(sweep())
        yield
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def shutdown(self, app):
        await asyncio.gather(*(ws.close(code=1001) for room in self.rooms.values() for ws in room.sockets))


def create_app(origin, behind_proxy=False):
    relay = Relay(origin, behind_proxy)

    @web.middleware
    async def validate(request, handler):
        if request.headers.get('Origin') not in (None, origin):
            return web.json_response({'error': '不允许跨站请求'}, status=403)
        try:
            return await handler(request)
        except web.HTTPException as exc:
            return web.json_response({'error': {
                404: '配对已失效或页面不存在', 413: '请求过大',
                429: '请求过于频繁，请稍后再试', 503: '中转繁忙，请稍后重试',
            }.get(exc.status, exc.reason)}, status=exc.status)
        except (ValueError, UnicodeError):
            return web.json_response({'error': '请求格式无效'}, status=400)

    async def headers(request, response):
        if not isinstance(response, web.WebSocketResponse):
            response.headers.update(SECURITY_HEADERS)

    app = web.Application(client_max_size=1024, middlewares=[validate])
    app.router.add_route('*', '/{path:.*}', relay.http)
    app.on_response_prepare.append(headers)
    app.on_shutdown.append(relay.shutdown)
    app.cleanup_ctx.append(relay.cleanup)
    return app


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=4197)
    parser.add_argument('--origin', required=True)
    parser.add_argument('--behind-proxy', action='store_true')
    args = parser.parse_args()
    web.run_app(create_app(args.origin, args.behind_proxy), host=args.host, port=args.port, access_log=None)
