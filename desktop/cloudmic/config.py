from __future__ import annotations
import json
import os
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlsplit

from . import bailian

DEFAULT_RELAY = 'https://cm.keran.cc'
LEGACY_RELAY_HOST = 'cloudmic-next.keran.workers.dev'
VOICES = {
    '晓晓 · 温柔自然': 'zh-CN-XiaoxiaoNeural',
    '云希 · 清晰青年': 'zh-CN-YunxiNeural',
    '晓伊 · 轻快亲切': 'zh-CN-XiaoyiNeural',
    '云健 · 沉稳有力': 'zh-CN-YunjianNeural',
    '晓臻 · 台湾女声': 'zh-TW-HsiaoChenNeural',
    '晓曼 · 粤语女声': 'zh-HK-HiuMaanNeural',
    'Jenny · English': 'en-US-JennyNeural',
}

def data_dir() -> Path:
    p = Path(os.environ.get('LOCALAPPDATA') or Path.home() / '.local' / 'share') / 'CloudMicNext'
    p.mkdir(parents=True, exist_ok=True)
    return p


def validate_relay(value: str) -> str:
    value = value.strip().rstrip('/')
    u = urlsplit(value)
    if u.scheme != 'https' or not u.hostname or u.username or u.password or u.query or u.fragment or u.path:
        raise ValueError('中转地址必须是 HTTPS 根地址，例如 https://cloudmic.example.com')
    if u.hostname == LEGACY_RELAY_HOST:
        raise ValueError('旧中转已停用，请使用 https://cm.keran.cc')
    return value


@dataclass(frozen=True)
class Settings:
    relay: str = DEFAULT_RELAY
    voice: str = 'zh-CN-XiaoxiaoNeural'
    engine: str = 'kokoro'
    kokoro_voice: int = 3
    rate: int = 0
    volume: float = 0.85
    device: str = ''
    preview: bool = False
    appearance: str = 'light'
    azure_region: str = 'eastasia'
    bailian_region: str = 'cn-beijing'
    bailian_workspace: str = ''
    bailian_model: str = bailian.DEFAULT_MODEL
    bailian_voice: str = bailian.DEFAULT_VOICE
    # API keys are stored separately in Windows Credential Manager.

    @classmethod
    def load(cls):
        try:
            obj = json.loads((data_dir() / 'settings.json').read_text('utf-8'))
            obj = {k: v for k, v in obj.items() if k in cls.__dataclass_fields__}
            if isinstance(obj.get('relay'), str) and urlsplit(obj['relay'].strip()).hostname == LEGACY_RELAY_HOST:
                obj['relay'] = DEFAULT_RELAY
            if obj.get('engine') == 'auto':
                obj['engine'] = 'kokoro'
            if type(obj.get('kokoro_voice')) is not int or not 0 <= obj['kokoro_voice'] <= 102:
                obj.pop('kokoro_voice', None)
            region = obj.get('bailian_region')
            if region not in bailian.REGIONS.values():
                region = 'cn-beijing'
            obj['bailian_region'] = region
            model = obj.get('bailian_model')
            if model not in bailian.model_options(region).values():
                model = bailian.DEFAULT_MODEL
            obj['bailian_model'] = model
            voices = bailian.voice_options(region, model).values()
            if obj.get('bailian_voice') not in voices:
                obj['bailian_voice'] = next(iter(voices))
            workspace = obj.get('bailian_workspace', '')
            try:
                obj['bailian_workspace'] = bailian.validate_workspace(workspace) if isinstance(workspace, str) else ''
            except ValueError:
                obj['bailian_workspace'] = ''
            s = cls(**obj)
            validate_relay(s.relay)
            if s.voice not in VOICES.values() or s.engine not in ('kokoro', 'matcha', 'edge', 'sapi', 'azure', 'bailian'):
                raise ValueError('Invalid settings')
            return cls(**{**asdict(s), 'rate': max(-50, min(50, int(s.rate))), 'volume': max(0.0, min(1.0, float(s.volume)))})
        except (OSError, ValueError, TypeError):
            return cls()

    def save(self):
        target = data_dir() / 'settings.json'
        fd, name = tempfile.mkstemp(dir=target.parent, suffix='.tmp')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump(asdict(self), f, ensure_ascii=False, indent=2)
            os.replace(name, target)
        finally:
            Path(name).unlink(missing_ok=True)
