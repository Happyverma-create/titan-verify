"""Audio pipe for HyperDive's existing mic, speaker monitor and barge-in workers."""

import sys
from pathlib import Path


def commands():
    base = [sys.executable, "-I", "-u", str(Path(__file__).resolve())]
    return dict(
        available=True, rec_cmd=base + ["mic"], mon_cmd=base + ["monitor"], play_cmd=base + ["play"], backend="WASAPI"
    )


def device(pa, kind, host_type):
    host = pa.get_host_api_info_by_type(host_type)
    if kind == "monitor":
        return pa.get_default_wasapi_loopback()
    return pa.get_device_info_by_index(host["defaultInputDevice" if kind == "mic" else "defaultOutputDevice"])


def main(kind):
    import numpy as np
    import pyaudiowpatch as audio

    with audio.PyAudio() as pa:
        dev = device(pa, kind, audio.paWASAPI)
        play = kind == "play"
        rate = int(dev["defaultSampleRate"])
        channels = int(dev["maxOutputChannels" if play else "maxInputChannels"])
        frames = round(rate / 100)
        opts = {"output_device_index" if play else "input_device_index": int(dev["index"])}
        stream = pa.open(
            format=audio.paInt16,
            channels=channels,
            rate=rate,
            frames_per_buffer=frames,
            input=not play,
            output=play,
            **opts,
        )
        try:
            while True:
                if play:
                    raw = sys.stdin.buffer.read(480)
                    if not raw:
                        break
                    samples = np.frombuffer(raw, dtype="<i2")
                    target = max(1, round(len(samples) * rate / 24000))
                    y = np.interp(np.arange(target) * 24000 / rate, np.arange(len(samples)), samples)
                    stream.write(np.repeat(y.astype("<i2"), channels).tobytes(), exception_on_underflow=False)
                else:
                    data = stream.read(frames, exception_on_overflow=False)
                    mono = np.frombuffer(data, dtype="<i2").reshape(-1, channels).mean(axis=1)
                    y = np.interp(np.arange(160) * rate / 16000, np.arange(len(mono)), mono)
                    sys.stdout.buffer.write(y.astype("<i2").tobytes())
                    sys.stdout.buffer.flush()
        finally:
            stream.stop_stream()
            stream.close()


if __name__ == "__main__":
    main(sys.argv[1])
