"""A small local transcription server for tools/voice_lab.

VoiceStudio's own /v1/audio/transcriptions runs WhisperX on the CPU here (~15 s per
clip: hours for the library build). This serves the NVIDIA Parakeet TDT 0.6b v3 (int8,
sherpa-onnx) model VoiceStudio already downloaded, about 0.5 s per clip on the CPU, in
VoiceStudio's own Python environment (it has sherpa-onnx), without touching any of its
settings:

    "E:\\Voice Studio\\VoiceStudio\\project\\.venv\\Scripts\\python.exe" ^
        tools\\voice_lab\\asr_worker.py [port]

POST /transcribe with a WAV body -> {"text": ...}. Only listens on 127.0.0.1.
(faster-whisper on the GPU would need cuDNN 8, which that environment doesn't have.)
"""
from __future__ import annotations

import glob
import io
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import soundfile as sf

MODELS = r"E:\Voice Studio\VoiceStudio\models"


def load():
    import sherpa_onnx
    found = glob.glob(os.path.join(
        MODELS, "models--csukuangfj--sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8",
        "snapshots", "*"))
    if not found:
        raise SystemExit("Parakeet model not found under " + MODELS)
    d = found[0]
    return sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=os.path.join(d, "encoder.int8.onnx"),
        decoder=os.path.join(d, "decoder.int8.onnx"),
        joiner=os.path.join(d, "joiner.int8.onnx"), tokens=os.path.join(d, "tokens.txt"),
        num_threads=int(os.environ.get("VNR_ASR_THREADS", "6")),
        model_type="nemo_transducer"), os.path.basename(os.path.dirname(os.path.dirname(d)))


def main() -> int:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 3911
    rec, name = load()
    lock = threading.Lock()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self._send(200, {"ok": True, "model": name})

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            data = self.rfile.read(n)
            try:
                x, sr = sf.read(io.BytesIO(data), dtype="float32", always_2d=True)
                with lock:
                    s = rec.create_stream()
                    s.accept_waveform(sr, x.mean(axis=1))
                    rec.decode_stream(s)
                    text = s.result.text.strip()
                self._send(200, {"text": text})
            except Exception as e:                    # noqa: BLE001
                self._send(500, {"error": str(e)})

        def _send(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    print(f"asr worker ready on {port} ({name})", flush=True)
    srv.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
