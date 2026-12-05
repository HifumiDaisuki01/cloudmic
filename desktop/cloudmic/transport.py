from __future__ import annotations
import asyncio
from dataclasses import replace
import json
import queue
import socket
import ssl
import threading
import time
import uuid
from urllib.request import getproxies, proxy_bypass
from urllib.parse import urlsplit, urlunsplit, urlencode
import aiohttp
import certifi
import websockets
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidStatus
from .config import Settings, validate_relay
from .speech import SpeechQueue, Synthesizer


class RelayError(RuntimeError):
    """A relay error with a safe, user-facing explanation."""


def relay_has_proxy(relay):
    return not proxy_bypass(urlsplit(relay).hostname or '') and bool(
        {'https', 'http', 'wss', 'ws', 'socks', 'all'}.intersection(getproxies()))


def relay_tls_context():
    context = ssl.create_default_context()
    context.load_verify_locations(cafile=certifi.where())
    return context


def describe_failure(exc):
    if isinstance(exc, TimeoutError):
        return '请求超时'
    if isinstance(exc, aiohttp.ClientConnectorCertificateError):
        exc = exc.certificate_error
    if isinstance(exc, ssl.SSLCertVerificationError):
        code = exc.verify_code
        reason = {
            9: '证书尚未生效，请检查系统时间',
            10: '证书已过期，请检查系统时间',
            18: '收到自签名证书，请检查代理',
            19: '证书链含不受信任的证书，请检查代理',
            20: '找不到可信的证书签发机构',
            21: '证书链未能连接到可信根证书',
            62: '站点证书与中转域名不匹配，请检查中转地址或代理',
        }.get(code, '证书未通过校验')
        return f'HTTPS 校验失败（{code}）：{reason}'
    if isinstance(exc, (aiohttp.ClientSSLError, ssl.SSLError)):
        return 'HTTPS 握手失败'
    if isinstance(exc, (aiohttp.ClientConnectorDNSError, socket.gaierror)):
        return '无法解析中转域名'
    if isinstance(exc, InvalidStatus):
        return f'WebSocket 返回 HTTP {exc.response.status_code}'
    if isinstance(exc, ConnectionClosed):
        return f'中转断开（{exc.code}）'
    if isinstance(exc, RelayError):
        return str(exc)
    if isinstance(exc, (aiohttp.ClientConnectionError, OSError, InvalidHandshake)):
        return '无法建立网络连接'
    return f'中转响应异常（{type(exc).__name__}）'


class Backend:
    def __init__(self, settings: Settings, play=None):
        if play is None:
            from .audio import play_audio
            play = play_audio
        self.play = play
        self.settings = settings
        self.events = queue.Queue(maxsize=512)
        self.loop = None
        self.room = None
        self.announced_room = None
        self.ws = None
        self.closing = False
        self.rotation = False
        self.speaker = None
        self.outbox = None
        self.connected = False
        self.audio_paused = False
        self.thread = threading.Thread(target=self._thread_main, daemon=True, name='CloudMic network')

    def emit(self, kind, **kwargs):
        try: self.events.put_nowait({'type': kind, **kwargs})
        except queue.Full:
            try: self.events.get_nowait()
            except queue.Empty: pass
            try: self.events.put_nowait({'type': kind, **kwargs})
            except queue.Full: pass

    def start(self): self.thread.start()

    def _thread_main(self):
        try: asyncio.run(self.run())
        except Exception as exc: self.emit('error', message=f'后台退出：{type(exc).__name__}')

    def call(self, action, *args):
        if self.loop and not self.closing:
            self.loop.call_soon_threadsafe(action, *args)

    def test(self, text, *, speakers_only=False):
        def enqueue():
            if self.audio_paused:
                self.status(str(uuid.uuid4()), 'failed', '正在配置虚拟麦克风，请稍等', 0)
            else:
                settings = replace(self.settings, preview=True) if speakers_only else self.settings
                self.speaker.enqueue(str(uuid.uuid4()), text, settings)
        self.call(enqueue)

    def stop_speech(self):
        if self.speaker: self.call(self.speaker.stop)

    def rotate(self):
        def rotate_now():
            self.rotation = True
            if self.speaker: self.speaker.stop()
            ws = self.ws
            if ws is not None:
                async def revoke():
                    try:
                        await ws.send('{"type":"revoke"}')
                    except ConnectionClosed:
                        return
                    await ws.close()

                asyncio.create_task(revoke())
        self.call(rotate_now)

    def close(self):
        def close_now():
            self.closing = True
            if self.speaker: self.speaker.stop()
            if self.ws: asyncio.create_task(self.ws.close())
        self.call(close_now)

    def status(self, id, state, detail, ms):
        obj = {'type': 'status', 'id': id, 'state': state, 'detail': detail, 'ms': ms}
        self.emit('speech', **{k:v for k,v in obj.items() if k != 'type'})
        if self.connected:
            try: self.outbox.put_nowait(obj)
            except asyncio.QueueFull: pass

    async def create_room(self, client, relay):
        async with client.post(relay + '/api/rooms', json={}, allow_redirects=False) as response:
            if response.status != 200:
                if response.status == 429:
                    raise RelayError('创建配对过于频繁，请稍候')
                raise RelayError(f'创建配对返回 HTTP {response.status}')
            data = await response.json()
            if data.get('protocol') != 2:
                raise RelayError('中转协议不匹配，请检查中转地址')
            self.room = {**data, 'relay': relay}

    async def authenticate(self, ws):
        await ws.send(json.dumps({'type': 'auth', 'role': 'host', 'key': self.room['hostKey']}))
        reply = json.loads(await asyncio.wait_for(ws.recv(), timeout=8))
        if reply.get('type') != 'ready' or reply.get('protocol') != 2:
            raise RelayError('中转未确认配对身份')
        self.connected = True
        self.emit('connection', state='on', message='中转已连接，等待手机')
        if self.announced_room != self.room['code']:
            self.emit('room', code=self.room['code'], url=self.room['pairUrl'], expires=self.room['pairExpiresAt'])
            self.announced_room = self.room['code']

    async def reader(self, ws):
        async for raw in ws:
            if raw == 'pong':
                continue
            obj = json.loads(raw)
            if obj.get('type') == 'peers':
                self.emit('peers', phones=obj.get('phones', 0))
            elif obj.get('type') == 'say':
                id = obj.get('id', '')
                if isinstance(id, str) and 8 <= len(id) <= 64:
                    if self.audio_paused:
                        self.status(id, 'failed', '正在配置虚拟麦克风，请稍等', 0)
                        continue
                    self.speaker.enqueue(id, obj.get('text', ''), self.settings)
            elif obj.get('type') == 'stop':
                self.speaker.stop()

    async def writer(self, ws):
        while True:
            try: obj = await asyncio.wait_for(self.outbox.get(), timeout=20)
            except TimeoutError:
                await ws.send('ping'); continue
            await ws.send(json.dumps(obj, ensure_ascii=False))

    async def run(self):
        self.loop = asyncio.get_running_loop()
        self.outbox = asyncio.Queue(maxsize=128)
        self.speaker = SpeechQueue(Synthesizer(), self.play, self.status)
        speech_task = asyncio.create_task(self.speaker.run())
        timeout = aiohttp.ClientTimeout(total=8, sock_connect=5)
        try:
            tls = relay_tls_context()
            async with (
                aiohttp.ClientSession(timeout=timeout, trust_env=False, connector=aiohttp.TCPConnector(ssl=tls)) as direct,
                aiohttp.ClientSession(timeout=timeout, trust_env=True, connector=aiohttp.TCPConnector(ssl=tls)) as system_proxy,
            ):
                delay = 1
                use_proxy = False
                tried_alternate = False
                while not self.closing:
                    tasks = []
                    failure = None
                    stage = '创建配对'
                    relay = self.settings.relay
                    try:
                        relay = validate_relay(relay)
                        if self.rotation or (self.room and self.room['relay'] != relay):
                            self.room = None
                            self.announced_room = None
                            self.rotation = False
                            self.emit('room_clear')
                        if not self.room or self.room['expiresAt'] <= time.time() * 1000:
                            self.emit('connection', state='wait', message='正在向中转申请配对码…')
                            await self.create_room(system_proxy if use_proxy else direct, relay)
                        if self.closing or self.rotation:
                            continue
                        stage = '连接 WebSocket'
                        u = urlsplit(self.room['relay'])
                        url = urlunsplit(('wss', u.netloc, '/ws', urlencode({'room': self.room['code']}), ''))
                        self.emit('connection', state='wait', message='已申请配对码，正在连接中转…')
                        async with websockets.connect(url, ssl=tls, proxy=True if use_proxy else None, open_timeout=8,
                                                      ping_interval=20, ping_timeout=15,
                                                      close_timeout=3, max_size=8192) as ws:
                            self.ws = ws
                            stage = '验证配对身份'
                            await self.authenticate(ws)
                            delay = 1
                            tried_alternate = False
                            stage = '保持连接'
                            tasks = [asyncio.create_task(self.reader(ws)), asyncio.create_task(self.writer(ws))]
                            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                            for task in done:
                                task.result()
                            if not self.closing and not self.rotation:
                                failure = '中转已关闭连接'
                    except InvalidStatus as exc:
                        if exc.response.status_code in (404, 410):
                            self.room = None
                            self.announced_room = None
                            self.emit('room_clear')
                        failure = describe_failure(exc)
                    except ConnectionClosed as exc:
                        if exc.code in (4001, 4003):
                            self.room = None
                            self.announced_room = None
                            self.emit('room_clear')
                        failure = describe_failure(exc)
                    except (aiohttp.ClientConnectionError, aiohttp.ClientHttpProxyError, OSError,
                            InvalidHandshake) as exc:
                        failure = describe_failure(exc)
                        if not tried_alternate and relay_has_proxy(relay):
                            tried_alternate = True
                            use_proxy = not use_proxy
                            route = '系统代理' if use_proxy else '直连'
                            self.emit('connection', state='wait', message=f'{stage}失败：{failure}，改用{route}…')
                            continue
                    except Exception as exc:
                        failure = describe_failure(exc)
                    finally:
                        self.connected = False
                        self.ws = None
                        for task in tasks:
                            task.cancel()
                        await asyncio.gather(*tasks, return_exceptions=True)
                        self.speaker.stop()
                        while not self.outbox.empty():
                            self.outbox.get_nowait()
                    if self.closing:
                        break
                    if self.rotation:
                        continue
                    if failure:
                        route = '系统代理' if use_proxy else '直连'
                        self.emit('connection', state='off', message=f'{stage}失败 · {route}：{failure}，{delay} 秒后重试')
                    for _ in range(delay * 5):
                        if self.closing or self.rotation:
                            break
                        await asyncio.sleep(0.2)
                    tried_alternate = False
                    delay = min(15, delay * 2)
        finally:
            self.speaker.stop()
            speech_task.cancel()
            await asyncio.gather(speech_task, return_exceptions=True)
