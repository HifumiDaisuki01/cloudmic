import base64
from dataclasses import replace
import io
import json
import threading
import wave

from aiohttp import WSMessage, WSMsgType
import pytest

from cloudmic import bailian, credentials
from cloudmic.config import Settings
from cloudmic.speech import Synthesizer


class Socket:
    def __init__(self, *frames):
        self.frames = iter(frames)
        self.sent = []

    async def send_json(self, obj):
        self.sent.append(obj)

    async def __aiter__(self):
        for frame in self.frames:
            yield frame


def text_frame(obj):
    return WSMessage(WSMsgType.TEXT, json.dumps(obj), '')


@pytest.mark.asyncio
@pytest.mark.parametrize('model,voice', [
    (bailian.DEFAULT_MODEL, bailian.DEFAULT_VOICE),
    (bailian.AUDIO_FLASH, 'longanhuan_v3.1'),
    (bailian.AUDIO_PLUS, 'xunanchuan_v3.1'),
])
async def test_duplex_speech_waits_for_task_and_collects_binary_audio(model, voice):
    socket = Socket(text_frame({'header': {'event': 'task-started'}}),
                    WSMessage(WSMsgType.BINARY, b'mp3 audio', ''),
                    text_frame({'header': {'event': 'task-finished'}}))
    audio = await bailian.duplex_speech(socket, model, voice, '去 B 点。', 1.25, threading.Event())
    assert audio == b'mp3 audio'
    assert [obj['header']['action'] for obj in socket.sent] == ['run-task', 'continue-task', 'finish-task']
    assert len({obj['header']['task_id'] for obj in socket.sent}) == 1
    assert socket.sent[0]['payload']['model'] == model
    assert socket.sent[0]['payload']['parameters']['voice'] == voice
    assert socket.sent[0]['payload']['parameters']['rate'] == 1.25
    assert socket.sent[1]['payload']['input']['text'] == '去 B 点。'


@pytest.mark.asyncio
async def test_qwen_wraps_pcm_in_wav_and_waits_for_completion():
    pcm = bytes([1, 0, 2, 0])
    socket = Socket(text_frame({'type': 'session.updated'}),
                    text_frame({'type': 'response.audio.delta', 'delta': base64.b64encode(pcm).decode()}),
                    text_frame({'type': 'response.done', 'response': {'status': 'completed'}}),
                    text_frame({'type': 'session.finished'}))
    audio = await bailian.qwen(socket, 'Cherry', '收到。', 0.8, threading.Event())
    with wave.open(io.BytesIO(audio), 'rb') as wav:
        assert wav.getframerate() == 24000
        assert wav.readframes(2) == pcm
    assert [obj['type'] for obj in socket.sent] == [
        'session.update', 'input_text_buffer.append', 'input_text_buffer.commit', 'session.finish',
    ]
    assert socket.sent[0]['session']['voice'] == 'Cherry'


@pytest.mark.asyncio
async def test_synthesizer_isolates_cache_by_model_voice_and_credential(monkeypatch):
    calls = []
    key = 'fake-local-key'
    monkeypatch.setattr(credentials, 'load_key', lambda target: key)

    async def synthesize(text, **kwargs):
        if not kwargs['token']:
            raise RuntimeError('missing key')
        calls.append((kwargs['model'], kwargs['voice']))
        return str(len(calls)).encode()

    monkeypatch.setattr(bailian, 'synthesize', synthesize)
    engine = Synthesizer()
    settings = Settings(engine='bailian')
    cancel = threading.Event()
    first = await engine.synthesize('你好', settings, cancel)
    assert await engine.synthesize('你好', settings, cancel) == first
    assert await engine.synthesize('你好', replace(settings, bailian_voice='longanhuan'), cancel) != first
    assert await engine.synthesize('你好', replace(settings, bailian_model='cosyvoice-v3-plus'), cancel) != first
    key = ''
    with pytest.raises(RuntimeError, match='missing key'):
        await engine.synthesize('你好', settings, cancel)
    assert len(calls) == 3


def test_settings_keep_bailian_preferences_without_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    settings = Settings(engine='bailian', bailian_model=bailian.QWEN, bailian_voice='Ethan',
                        bailian_workspace='llm-test')
    settings.save()
    assert Settings.load() == settings
    data = json.loads((tmp_path / 'CloudMicNext' / 'settings.json').read_text(encoding='utf-8'))
    assert not any('key' in name or 'token' in name for name in data)
    assert bailian.endpoint(settings.bailian_region, settings.bailian_workspace, settings.bailian_model).startswith(
        'wss://llm-test.cn-beijing.maas.aliyuncs.com/')
    with pytest.raises(ValueError):
        bailian.endpoint('cn-beijing', 'workspace.attacker.example', bailian.DEFAULT_MODEL)


def test_qwen_audio_model_and_voice_catalog_matches_region():
    assert tuple(bailian.model_options('ap-southeast-1', 'Qwen-Audio 3.1').values()) == (
        bailian.AUDIO_FLASH, bailian.AUDIO_PLUS,
    )
    assert 'cosyvoice-v2' not in bailian.model_options('ap-southeast-1', 'CosyVoice').values()
    assert 'anmingyuan_v3.1' in bailian.voice_options('cn-beijing', bailian.AUDIO_FLASH).values()
    assert 'anmingyuan_v3.1' not in bailian.voice_options('ap-southeast-1', bailian.AUDIO_FLASH).values()
    assert 'anmingyuan_v3.1' not in bailian.voice_options('cn-beijing', bailian.AUDIO_PLUS).values()
