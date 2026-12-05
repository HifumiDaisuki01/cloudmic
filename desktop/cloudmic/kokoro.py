"""In-process Kokoro v1.1 Chinese/English INT8 synthesis."""
from __future__ import annotations

import io
from pathlib import Path
import sys
import threading
import wave

MODEL_DIR = 'kokoro-int8-multi-lang-v1_1'
VOICES = {'普通话女声 · 001': 3, '普通话女声 · 007': 9,
          '普通话男声 · 009': 58, '普通话男声 · 028': 69,
          '英语女声 · Maple': 0}


def model_path():
    root = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[1]))
    return root / 'vendor' / MODEL_DIR


class Kokoro:
    def __init__(self):
        self.model = None
        self.lock = threading.Lock()

    def synthesize(self, text: str, speaker: int, rate: int, cancel: threading.Event):
        # A cancelled asyncio task can leave its native worker briefly active.
        with self.lock:
            if cancel.is_set():
                return b''
            import numpy as np
            import sherpa_onnx

            if self.model is None:
                folder = model_path()
                if not (folder / 'model.int8.onnx').is_file():
                    raise RuntimeError('缺少 Kokoro 离线模型，请使用完整的 CloudMic 安装包')
                model = sherpa_onnx.OfflineTtsKokoroModelConfig(
                    model=str(folder / 'model.int8.onnx'),
                    voices=str(folder / 'voices.bin'),
                    tokens=str(folder / 'tokens.txt'),
                    lexicon=','.join(str(folder / name) for name in ('lexicon-us-en.txt', 'lexicon-zh.txt')),
                    data_dir=str(folder / 'espeak-ng-data'),
                )
                config = sherpa_onnx.OfflineTtsConfig(
                    model=sherpa_onnx.OfflineTtsModelConfig(kokoro=model, num_threads=2, provider='cpu'),
                    rule_fsts=','.join(str(folder / name) for name in ('phone-zh.fst', 'date-zh.fst', 'number-zh.fst')),
                    max_num_sentences=1,
                )
                if not config.validate():
                    raise RuntimeError('Kokoro 模型文件不完整')
                self.model = sherpa_onnx.OfflineTts(config)

            if cancel.is_set():
                return b''
            audio = self.model.generate(text, sid=speaker, speed=1 + rate / 100,
                                        callback=lambda samples, progress: int(not cancel.is_set()))
            if cancel.is_set():
                return b''
            if len(audio.samples) == 0:
                raise RuntimeError('Kokoro 未生成语音')
            pcm = (np.clip(audio.samples, -1, 1) * 32767).astype('<i2').tobytes()
            out = io.BytesIO()
            with wave.open(out, 'wb') as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(audio.sample_rate)
                wav.writeframes(pcm)
            return out.getvalue()
