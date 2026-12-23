"""One isolated libtesseract worker per session. No images on disk or network."""
import ctypes
import os
from pathlib import Path
import select
import struct
import subprocess
import sys
import threading
import time

_SIZE = struct.Struct("!I")
_DIMENSIONS = struct.Struct("!II")
_MAX_PIXELS = 64 * 1024 * 1024


def _serve():
    lib = ctypes.CDLL("libtesseract.so.5")
    pointer, string, number = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int
    signatures = {
        "TessBaseAPICreate": (pointer, []),
        "TessBaseAPIInit3": (number, [pointer, string, string]),
        "TessBaseAPISetPageSegMode": (None, [pointer, number]),
        "TessBaseAPISetImage": (None, [pointer, string, number, number, number, number]),
        "TessBaseAPIGetTsvText": (pointer, [pointer, number]),
        "TessDeleteText": (None, [pointer]),
        "TessBaseAPIClear": (None, [pointer]),
        "TessBaseAPIDelete": (None, [pointer]),
    }
    for name, (result, args) in signatures.items():
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = result, args
    api = lib.TessBaseAPICreate()
    if not api:
        return
    try:
        if lib.TessBaseAPIInit3(api, None, b"eng") != 0:
            return
        lib.TessBaseAPISetPageSegMode(api, 11)
        source, sink = sys.stdin.buffer, sys.stdout.buffer
        while header := source.read(_DIMENSIONS.size):
            width, height = _DIMENSIONS.unpack(header)
            if not 0 < width * height <= _MAX_PIXELS:
                break
            pixels = source.read(width * height)
            if len(pixels) != width * height:
                break
            lib.TessBaseAPISetImage(api, pixels, width, height, 1, width)
            raw = lib.TessBaseAPIGetTsvText(api, 0)
            if not raw:
                break
            try:
                result = ctypes.string_at(raw)
            finally:
                lib.TessDeleteText(raw)
                lib.TessBaseAPIClear(api)
            sink.write(_SIZE.pack(len(result)))
            sink.write(result)
            sink.flush()
    finally:
        lib.TessBaseAPIDelete(api)


class OCRWorker:
    def __init__(self):
        self.proc = None
        self.lock = threading.Lock()

    def start(self):
        if self.proc is None:
            self.proc = subprocess.Popen(
                [sys.executable, "-I", "-u", str(Path(__file__).resolve()), "--worker"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0,
                env={**os.environ, "OMP_THREAD_LIMIT": "1"})
            os.set_blocking(self.proc.stdin.fileno(), False)

    def close(self):
        proc, self.proc = self.proc, None
        if proc is not None:
            proc.stdin.close()
            proc.stdout.close()
            try:
                proc.wait(timeout=0.1)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

    def read(self, image, timeout=1.2):
        if image.mode != "L" or not 0 < image.width * image.height <= _MAX_PIXELS:
            raise ValueError("Expected a bounded grayscale image")
        with self.lock:
            self.start()
            deadline = time.monotonic() + timeout
            source, sink = self.proc.stdout.fileno(), self.proc.stdin.fileno()
            def receive(n):
                data = bytearray()
                while len(data) < n:
                    if not select.select([source], [], [], max(0, deadline - time.monotonic()))[0]:
                        raise TimeoutError("OCR response timed out")
                    chunk = os.read(source, n - len(data))
                    if not chunk:
                        raise BrokenPipeError("OCR worker exited")
                    data.extend(chunk)
                return bytes(data)

            for part in (_DIMENSIONS.pack(*image.size), image.tobytes()):
                view = memoryview(part)
                while view:
                    if not select.select([], [sink], [], max(0, deadline - time.monotonic()))[1]:
                        raise TimeoutError("OCR request timed out")
                    view = view[os.write(sink, view):]
            length, = _SIZE.unpack(receive(_SIZE.size))
            if length > 16 * 1024 * 1024:
                raise OSError("Oversized OCR response")
            return receive(length)


if __name__ == "__main__" and sys.argv[1:] == ["--worker"]:
    _serve()
