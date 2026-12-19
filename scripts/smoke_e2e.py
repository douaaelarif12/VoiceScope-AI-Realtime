"""Exercise real model startup, enrollment, analysis, persistence, and exports.

The prepared audio is synthetic and validates the demo flow only, not speaker accuracy.
"""
import io
import json
import sys
import tempfile
import time
from pathlib import Path

import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fastapi.testclient import TestClient
from services.acoustics import SR, read_wav
from services import speakers
from services.speakers import ProfileStore
import server


def encode_wav(wav):
    buffer = io.BytesIO()
    sf.write(buffer, wav, SR, format="WAV")
    return buffer.getvalue()


def main():
    sample_path = ROOT/"frontend"/"public"/"voicescope-demo.wav"
    if not sample_path.is_file():
        raise SystemExit(f"Prepared demo audio missing: {sample_path}")
    wav = read_wav(sample_path.read_bytes())
    if len(wav) < 15*SR:
        raise SystemExit("Prepared demo audio must contain at least 15 seconds.")

    Path("tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="e2e-", dir="tmp") as directory:
        server.store = ProfileStore(Path(directory)/"voices.json")
        server.results.clear()
        with TestClient(server.app, base_url="http://localhost") as client:
            # Models warm up in a background thread: wait for the cached status.
            deadline = time.monotonic() + 1800
            while True:
                health = client.get("/api/etat")
                health.raise_for_status()
                health_data = health.json()
                if not health_data["warming"] or time.monotonic() > deadline:
                    break
                time.sleep(5)
            if not health_data["ready"]:
                raise RuntimeError(f"Model inference checks failed: {health_data['models']}")

            enrolled = client.post(
                "/api/personnes",
                data={"nom":"Demo synthétique", "consentement":"true"},
                files={"audio":("enrollment.wav", encode_wav(wav[:15*SR]), "audio/wav")},
            )
            enrolled.raise_for_status()

            response = client.post(
                "/api/analyse",
                data={
                    "modele":"base",
                    "langue":"en",
                    "classification":"true",
                    "seuil":str(speakers.default_threshold()),
                },
                files={"audio":("voicescope-demo.wav", sample_path.read_bytes(), "audio/wav")},
            )
            response.raise_for_status()
            result = response.json()
            if not result["stt"] or not result["classifier"].startswith("YAMNet"):
                raise RuntimeError("Real transcription or YAMNet analysis did not complete.")

            exports = {}
            for kind in ("json", "csv", "txt", "pdf"):
                exported = client.get(f'/api/sessions/{result["id"]}/export/{kind}')
                exported.raise_for_status()
                if kind == "pdf" and not exported.content.startswith(b"%PDF"):
                    raise RuntimeError("PDF export did not return a PDF document.")
                exports[kind] = len(exported.content)

            summary = {
                "status":"PASS",
                "sample":"synthetic local audio; no speaker-accuracy claim",
                "startup_seconds":health_data["startup_seconds"],
                "models":health_data["models"],
                "enrollment_http":enrolled.status_code,
                "enrolled_profiles":len(enrolled.json()["personnes"]),
                "analysis_http":response.status_code,
                "duration_seconds":result["duree"],
                "processing_seconds":result["processing_seconds"],
                "vad":result["vad"],
                "stt":result["stt"],
                "transcription_segments":len(result["transcriptions"]),
                "classifier":result["classifier"],
                "sound_events":len(result["events"]),
                "warnings":result["warnings"],
                "export_bytes":exports,
            }
            Path("tmp/e2e-summary.json").write_text(
                json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            print(json.dumps(summary, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    main()
