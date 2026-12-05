from array import array
import io
import threading
import wave

import pytest

try:
    from cloudmic import audio
except OSError as exc:
    pytest.skip(f'PortAudio unavailable: {exc}', allow_module_level=True)


def sample_wav(rate):
    output = io.BytesIO()
    with wave.open(output, 'wb') as wav:
        wav.setparams((1, 2, rate, 0, 'NONE', 'not compressed'))
        wav.writeframes(array('h', [8192] * (rate // 10)).tobytes())
    return output.getvalue()


def test_plays_native_mono_float_without_dropping_pcm(monkeypatch):
    device = audio.OutputDevice(2, 'CABLE Input', True, 48000)
    monkeypatch.setattr(audio, 'choose_output', lambda *args: device)
    monkeypatch.setattr(audio.sd, 'check_output_settings', lambda **kwargs: None)
    played = []
    opened = {}

    class Status:
        output_underflow = False

    class Stream:
        def __init__(self, **kwargs):
            opened.update(kwargs)

        def __enter__(self):
            try:
                while True:
                    block = bytearray(400 * 4)
                    try:
                        opened['callback'](block, 400, None, Status())
                    finally:
                        played.extend(array('f', block))
            except audio.sd.CallbackStop:
                opened['finished_callback']()
            return self

        def __exit__(self, *args):
            pass

    monkeypatch.setattr(audio.sd, 'RawOutputStream', Stream)
    audio._play_audio(sample_wav(24000), '', False, 0.5, threading.Event())
    assert (opened['samplerate'], opened['channels'], opened['dtype'], opened['latency']) == (
        24000, 1, 'float32', 'high',
    )
    assert len(played) == 2400
    assert played[0] == pytest.approx(0.125)
    assert played[-1] == pytest.approx(0.125)


def test_resamples_only_when_endpoint_rejects_source_rate(monkeypatch):
    device = audio.OutputDevice(2, 'CABLE Input', True, 48000)

    def check(*, samplerate, channels, **kwargs):
        if (samplerate, channels) != (48000, 2):
            raise audio.sd.PortAudioError('format not available')

    monkeypatch.setattr(audio.sd, 'check_output_settings', check)
    data, rate, channels = audio.decode_for_output(sample_wav(16000), device, 1.0)
    assert (rate, channels) == (48000, 2)
    assert len(data) == 4800 * 2 * 4
