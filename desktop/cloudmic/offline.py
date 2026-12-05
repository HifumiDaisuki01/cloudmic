"""In-process Kokoro and Matcha Chinese/English synthesis."""
from __future__ import annotations

import io
from pathlib import Path
import sys
import threading
import wave

MODEL_DIR = 'kokoro-int8-multi-lang-v1_1'
MATCHA_DIR = 'matcha-icefall-zh-en'
MATCHA_VOCODER = 'vocos-16khz-univ.onnx'
VOICES = {'普通话女声 · 001': 3, '普通话女声 · 007': 9,
          '普通话男声 · 009': 58, '普通话男声 · 028': 69,
          '英语女声 · Maple': 0}


def model_path(model_dir=MODEL_DIR):
    root = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[1]))
    return root / 'vendor' / model_dir


def kokoro_config(sherpa, path):
    return sherpa.OfflineTtsKokoroModelConfig(
        model=str(path / 'model.int8.onnx'),
        voices=str(path / 'voices.bin'),
        tokens=str(path / 'tokens.txt'),
        lexicon=','.join(str(path / name) for name in ('lexicon-us-en.txt', 'lexicon-zh.txt')),
        data_dir=str(path / 'espeak-ng-data'),
    )


def matcha_config(sherpa, path):
    return sherpa.OfflineTtsMatchaModelConfig(
        acoustic_model=str(path / 'model-steps-3.onnx'),
        vocoder=str(path / MATCHA_VOCODER),
        tokens=str(path / 'tokens.txt'),
        lexicon=str(path / 'lexicon.txt'),
        data_dir=str(path / 'espeak-ng-data'),
    )


class OfflineVoice:
    def __init__(self, engine):
        self.engine = engine
        self.model = None
        self.lock = threading.Lock()

    def load(self, sherpa):
        if self.engine == 'matcha':
            folder = model_path(MATCHA_DIR)
            if not (folder / 'model-steps-3.onnx').is_file() or not (folder / MATCHA_VOCODER).is_file():
                raise RuntimeError('缺少 Matcha 模型，请使用完整的 CloudMic 安装包')
            model = sherpa.OfflineTtsModelConfig(matcha=matcha_config(sherpa, folder), num_threads=2, provider='cpu')
        else:
            folder = model_path()
            if not (folder / 'model.int8.onnx').is_file():
                raise RuntimeError('缺少 Kokoro 模型，请使用完整的 CloudMic 安装包')
            model = sherpa.OfflineTtsModelConfig(kokoro=kokoro_config(sherpa, folder), num_threads=2, provider='cpu')
        config = sherpa.OfflineTtsConfig(
            model=model,
            rule_fsts=','.join(str(folder / name) for name in ('phone-zh.fst', 'date-zh.fst', 'number-zh.fst')),
            max_num_sentences=1,
        )
        if not config.validate():
            raise RuntimeError('离线语音模型文件不完整')
        return sherpa.OfflineTts(config)

    def synthesize(self, text: str, speaker: int, rate: int, cancel: threading.Event):
        # A cancelled asyncio task can leave its native worker briefly active.
        with self.lock:
            if cancel.is_set():
                return b''
            import numpy as np
            import sherpa_onnx

            if self.model is None:
                self.model = self.load(sherpa_onnx)

            if cancel.is_set():
                return b''
            audio = self.model.generate(text, sid=speaker, speed=1 + rate / 100,
                                        callback=lambda samples, progress: int(not cancel.is_set()))
            if cancel.is_set():
                return b''
            if len(audio.samples) == 0:
                raise RuntimeError('离线模型未生成语音')
            pcm = (np.clip(audio.samples, -1, 1) * 32767).astype('<i2').tobytes()
            out = io.BytesIO()
            with wave.open(out, 'wb') as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(audio.sample_rate)
                wav.writeframes(pcm)
            return out.getvalue()
