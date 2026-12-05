"""Alibaba Cloud Model Studio speech synthesis over its native WebSocket APIs."""
from __future__ import annotations

import asyncio
import base64
import binascii
import io
import json
import re
import uuid
import wave

import aiohttp

REGIONS = {'华北 2 · 北京': 'cn-beijing', '新加坡': 'ap-southeast-1'}
SHARED_HOSTS = {'cn-beijing': 'dashscope.aliyuncs.com', 'ap-southeast-1': 'dashscope-intl.aliyuncs.com'}
QWEN = 'qwen3-tts-flash-realtime'
AUDIO_FLASH = 'qwen-audio-3.1-tts-flash'
AUDIO_PLUS = 'qwen-audio-3.1-tts-plus'
DEFAULT_MODEL = 'cosyvoice-v3-flash'
DEFAULT_VOICE = 'longanyang'
MODELS = {
    'Qwen-Audio 3.1 Flash': AUDIO_FLASH,
    'Qwen-Audio 3.1 Plus': AUDIO_PLUS,
    'CosyVoice V3 Flash': DEFAULT_MODEL,
    'CosyVoice V3 Plus': 'cosyvoice-v3-plus',
    'CosyVoice V2': 'cosyvoice-v2',
    '千问 3 TTS Flash Realtime': QWEN,
}
MODEL_GROUPS = {
    'Qwen-Audio 3.1': (AUDIO_FLASH, AUDIO_PLUS),
    'CosyVoice': (DEFAULT_MODEL, 'cosyvoice-v3-plus', 'cosyvoice-v2'),
    '千问 3': (QWEN,),
}
MODEL_DETAILS = {
    AUDIO_FLASH: '低延迟流式合成，适合游戏短句和实时对话。',
    AUDIO_PLUS: '侧重音质与表现力，适合旁白和角色演绎。',
    DEFAULT_MODEL: 'CosyVoice 的快速合成版本，适合短句。',
    'cosyvoice-v3-plus': '侧重音色表现力，支持龙安洋和龙安欢。',
    'cosyvoice-v2': '支持龙小淳、龙三叔等预置音色。',
    QWEN: '实时合成，支持芊悦、晨煦等千问音色。',
}
AUDIO_VOICES = {
    '龙安欢 · 元气女声': 'longanhuan_v3.1',
    '龙安灵心 · 温柔女声': 'longanlingxin_v3.1',
    '许南川 · 磁性男声': 'xunanchuan_v3.1',
    '龙安风悦 · 亲切女声': 'longanfengyue_v3.1',
}
V3_VOICES = {'龙安洋 · 阳光男声': DEFAULT_VOICE, '龙安欢 · 元气女声': 'longanhuan'}
MAX_AUDIO_BYTES = 4_000_000
SAMPLE_RATE = 24000


def model_options(region, group=None):
    allowed = MODEL_GROUPS[group] if group else MODELS.values()
    return {label: model for label, model in MODELS.items()
            if model in allowed and (region == 'cn-beijing' or model != 'cosyvoice-v2')}


def voice_options(region, model):
    if model in (AUDIO_FLASH, AUDIO_PLUS):
        if model == AUDIO_FLASH and region == 'cn-beijing':
            return {**AUDIO_VOICES, '安明远 · 清亮男声': 'anmingyuan_v3.1',
                    '温怀清 · 柔和女声': 'wenhuaiqing_v3.1'}
        return AUDIO_VOICES
    if model == QWEN:
        return {'芊悦 · Cherry': 'Cherry', '晨煦 · Ethan': 'Ethan',
                '千雪 · Chelsie': 'Chelsie', '苏瑶 · Serena': 'Serena'}
    if model == 'cosyvoice-v2':
        return {'龙小淳 · 知性女声': 'longxiaochun_v2', '龙三叔 · 沉稳男声': 'longsanshu',
                '龙婉君 · 柔和女声': 'longwanjun'}
    return V3_VOICES if region == 'ap-southeast-1' or model == 'cosyvoice-v3-plus' else {
        **V3_VOICES, '龙安欢 V3 · 元气女声': 'longanhuan_v3', '龙颜 · 温暖女声': 'longyan_v3',
    }


def validate_workspace(workspace):
    if workspace and not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9-]{0,62}', workspace):
        raise ValueError('百炼业务空间 ID 格式不正确')
    return workspace


def endpoint(region, workspace, model):
    validate_workspace(workspace)
    if region not in SHARED_HOSTS or model not in model_options(region).values():
        raise ValueError('百炼模型或地域不受支持')
    host = f'{workspace}.{region}.maas.aliyuncs.com' if workspace else SHARED_HOSTS[region]
    path = f'realtime?model={QWEN}' if model == QWEN else 'inference'
    return f'wss://{host}/api-ws/v1/{path}'


def error_code(value):
    # Provider text may contain submitted text or request data. Report only short codes.
    return value if isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,64}', value) else '未知错误'


def add_audio(audio, chunk):
    audio.extend(chunk)
    if len(audio) > MAX_AUDIO_BYTES:
        raise RuntimeError('百炼返回的音频过大')


async def duplex_speech(ws, model, voice, text, speed, cancel):
    task_id = uuid.uuid4().hex
    audio = bytearray()

    async def send(action, payload):
        await ws.send_json({
            'header': {'action': action, 'task_id': task_id, 'streaming': 'duplex'},
            'payload': payload,
        })

    await send('run-task', {
        'task_group': 'audio', 'task': 'tts', 'function': 'SpeechSynthesizer',
        'model': model, 'input': {},
        'parameters': {'text_type': 'PlainText', 'voice': voice, 'format': 'mp3',
                       'sample_rate': SAMPLE_RATE, 'rate': speed},
    })
    async for frame in ws:
        if cancel.is_set():
            raise asyncio.CancelledError
        if frame.type == aiohttp.WSMsgType.BINARY:
            add_audio(audio, frame.data)
        elif frame.type == aiohttp.WSMsgType.TEXT:
            header = frame.json()['header']
            event = header.get('event')
            if event == 'task-started':
                await send('continue-task', {'input': {'text': text}})
                await send('finish-task', {'input': {}})
            elif event == 'task-finished':
                return bytes(audio)
            elif event == 'task-failed':
                raise RuntimeError(f"百炼合成失败（{error_code(header.get('error_code'))}）")
    raise RuntimeError('百炼连接在语音合成完成前关闭')


async def qwen(ws, voice, text, speed, cancel):
    audio = bytearray()

    async def send(event, **payload):
        await ws.send_json({'event_id': uuid.uuid4().hex, 'type': event, **payload})

    await send('session.update', session={
        'voice': voice, 'mode': 'commit', 'response_format': 'pcm',
        'sample_rate': SAMPLE_RATE, 'speech_rate': speed,
    })
    async for frame in ws:
        if cancel.is_set():
            raise asyncio.CancelledError
        if frame.type != aiohttp.WSMsgType.TEXT:
            continue
        data = frame.json()
        match data.get('type'):
            case 'session.updated':
                await send('input_text_buffer.append', text=text)
                await send('input_text_buffer.commit')
            case 'response.audio.delta':
                add_audio(audio, base64.b64decode(data['delta'], validate=True))
            case 'response.done':
                response = data.get('response', {})
                if response.get('status') == 'failed':
                    raise RuntimeError('百炼合成失败')
                await send('session.finish')
            case 'session.finished':
                if not audio or len(audio) % 2:
                    raise RuntimeError('百炼返回的 PCM 音频无效')
                out = io.BytesIO()
                with wave.open(out, 'wb') as wav:
                    wav.setparams((1, 2, SAMPLE_RATE, 0, 'NONE', 'not compressed'))
                    wav.writeframes(audio)
                return out.getvalue()
            case 'error':
                raise RuntimeError(f"百炼合成失败（{error_code(data.get('error', {}).get('code'))}）")
    raise RuntimeError('百炼连接在语音合成完成前关闭')


async def synthesize(text, *, token, region, workspace, model, voice, rate, cancel):
    if cancel.is_set():
        raise asyncio.CancelledError
    if not token:
        raise RuntimeError('请在设置中填写阿里云百炼 API Key')
    if voice not in voice_options(region, model).values():
        raise ValueError('此音色与所选百炼模型不兼容')
    url = endpoint(region, workspace, model)
    try:
        async with asyncio.timeout(15):
            async with aiohttp.ClientSession(trust_env=True) as session:
                async with session.ws_connect(url, headers={'Authorization': f'Bearer {token}'},
                                              max_msg_size=1_000_000) as ws:
                    speed = max(0.5, min(2.0, 1 + rate / 100))
                    audio = (await qwen(ws, voice, text, speed, cancel) if model == QWEN
                             else await duplex_speech(ws, model, voice, text, speed, cancel))
    except aiohttp.WSServerHandshakeError as exc:
        if exc.status in (401, 403):
            raise RuntimeError(f'百炼鉴权失败（HTTP {exc.status}），请检查密钥、地域和业务空间') from None
        raise RuntimeError(f'百炼连接失败（HTTP {exc.status}）') from None
    except TimeoutError:
        raise RuntimeError('百炼语音合成超时') from None
    except aiohttp.ClientError:
        raise RuntimeError('无法连接百炼语音服务') from None
    except (KeyError, TypeError, json.JSONDecodeError, binascii.Error):
        raise RuntimeError('百炼返回了无法解析的语音数据') from None
    if not audio:
        raise RuntimeError('百炼未返回音频')
    return audio
