"""Audio output is deliberately blocking and only called on a worker thread."""
from __future__ import annotations
import threading
import numpy as np
from dataclasses import dataclass
import miniaudio
import sounddevice as sd

_AUDIO_LOCK = threading.RLock()

@dataclass(frozen=True)
class OutputDevice:
    index: int
    name: str
    cable: bool
    samplerate: int


def outputs():
    result = []
    for i, device in enumerate(sd.query_devices()):
        if device['max_output_channels'] <= 0:
            continue
        # WASAPI avoids truncated MME names and duplicate devices.
        host = sd.query_hostapis(device['hostapi'])['name']
        if 'WASAPI' not in host:
            continue
        name = device['name']
        result.append(OutputDevice(i, name, 'cable input' in name.lower(), int(device['default_samplerate'])))
    return result


def choose_output(name: str, preview: bool):
    devices = outputs()
    if preview:
        # Preview must go to a physical/default device, not silently to CABLE.
        default = sd.default.device[1]
        match = next((d for d in devices if d.index == default and not d.cable), None)
        match = match or next((d for d in devices if not d.cable), None)
    else:
        match = next((d for d in devices if name and d.name == name), None)
        match = match or next((d for d in devices if d.cable), None)
    if match is None:
        raise RuntimeError('未找到输出设备。游戏语音需先安装 VB-CABLE；仅试听可打开“扬声器试听”。')
    return match


def output_format(device, source_rate):
    for rate in dict.fromkeys((source_rate, device.samplerate)):
        for channels in (1, 2):
            try:
                sd.check_output_settings(device=device.index, channels=channels, dtype='float32', samplerate=rate)
                return rate, channels
            except sd.PortAudioError:
                continue
    raise RuntimeError('所选设备无法打开兼容的音频格式，请切换输出设备')


def decode_for_output(data, device, volume):
    if data[:4] == b'RIFF' and data[8:12] == b'WAVE':
        source_rate = miniaudio.wav_get_info(data).sample_rate
    else:
        source_rate = miniaudio.mp3_get_info(data).sample_rate
    rate, channels = output_format(device, source_rate)
    decoded = miniaudio.decode(data, output_format=miniaudio.SampleFormat.FLOAT32,
                               nchannels=channels, sample_rate=rate)
    samples = np.asarray(decoded.samples, dtype=np.float32)
    if volume != 1.0:
        samples = np.clip(samples * volume, -1.0, 1.0)
    return samples.tobytes(), rate, channels


def _play_audio(data: bytes, device_name: str, preview: bool, volume: float, cancel: threading.Event, started=None):
    device = choose_output(device_name, preview)
    data, rate, channels = decode_for_output(data, device, volume)
    if cancel.is_set():
        return
    pcm = memoryview(data)
    position = 0
    finished = threading.Event()
    underflow = False

    def feed(output, frames, time_info, status):
        nonlocal position, underflow
        # PortAudio can report an empty buffer while starting the stream.
        if status.output_underflow and position:
            underflow = True
        count = min(len(output), len(pcm) - position)
        output[:count] = pcm[position:position + count]
        output[count:] = bytes(len(output) - count)
        position += count
        if position == len(pcm):
            raise sd.CallbackStop

    with sd.RawOutputStream(device=device.index, samplerate=rate, channels=channels, dtype='float32',
                            latency='high', callback=feed, finished_callback=finished.set) as stream:
        if started:
            started()
        while not finished.wait(0.02):
            if cancel.is_set():
                stream.abort()
                return
    if underflow:
        raise RuntimeError('音频输出缓冲不足，声音可能断续')


def play_audio(*args):
    with _AUDIO_LOCK:
        return _play_audio(*args)


def reinitialize():
    """Refresh PortAudio's endpoint snapshot after driver installation, while idle."""
    with _AUDIO_LOCK:
        sd._terminate()
        sd._initialize()
        return outputs()
