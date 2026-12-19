"""Time backend stages on deterministic synthetic 30s and 5s audio.

The generated harmonic signal is a latency fixture, not speech-quality evidence.
"""
import io
import json
import os
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def signal(seconds):
    rate = 16000
    t = np.arange(int(rate * seconds), dtype=np.float32) / rate
    envelope = 0.12 * (0.5 + 0.5 * np.sin(2 * np.pi * 2.2 * t))
    return (
        envelope
        * (
            np.sin(2 * np.pi * 130 * t)
            + 0.45 * np.sin(2 * np.pi * 260 * t)
            + 0.2 * np.sin(2 * np.pi * 390 * t)
        )
        / 1.65
    ).astype(np.float32)


def wav_bytes(samples):
    stream = io.BytesIO()
    sf.write(stream, samples, 16000, format="WAV", subtype="PCM_16")
    return stream.getvalue()


def timed(name, call, summarize=lambda value: str(value)):
    started = time.perf_counter()
    try:
        value = call()
        row = {
            "stage": name,
            "seconds": round(time.perf_counter() - started, 6),
            "ok": True,
            "result": summarize(value),
        }
    except Exception as exc:
        value = None
        row = {
            "stage": name,
            "seconds": round(time.perf_counter() - started, 6),
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
        }
    print(json.dumps(row, ensure_ascii=True), flush=True)
    return value


def model_state(speakers, transcription, sound_classifier):
    return {
        "speaker_model": speakers.current_model(),
        "speaker_encoder_loaded": speakers.current_model() in speakers._encoders,
        "whisper_loaded_sizes": list(transcription.loaded_sizes()),
        "whisper_backends": transcription.backend_name(),
        "yamnet_loaded": sound_classifier._session is not None,
    }


def main():
    import services.acoustics as acoustics
    import services.speakers as speakers
    import services.transcription as transcription
    import services.vad as vad
    import services.sound_classifier as sound_classifier
    from services.pipeline import analyse as run_analysis

    samples_30 = signal(30)
    samples_5 = samples_30[: 5 * 16000]
    raw_30 = wav_bytes(samples_30)
    raw_5 = wav_bytes(samples_5)
    print(json.dumps({"sample": "30s synthetic harmonics; 16kHz mono", "bytes": len(raw_30)}))
    print(json.dumps({"model_state_before": model_state(speakers, transcription, sound_classifier)}))

    decoded = timed("decode_30s", lambda: acoustics.read_wav(raw_30),
                    lambda value: f"{len(value) / 16000:.1f}s, {len(value)} samples")
    if decoded is None:
        return 1
    timed("acoustics_30s", lambda: acoustics.analyse_frequency(decoded),
          lambda value: f'{len(value["niveaux"])} level frames, {len(value["waveform"])} waveform points')
    regions = timed("vad_30s", lambda: vad.speech_regions(decoded),
                    lambda value: f"{len(value[0])} regions via {value[1]}")
    speech_regions = regions[0] if regions else []
    timed("profile_templates", lambda: speakers.ProfileStore(Path(tempfile.gettempdir()) / "voicescope-benchmark-unused.json").templates(),
          lambda value: f"{len(value)} profiles")
    timed("speaker_identify_no_profiles_5s",
          lambda: speakers.identify(samples_5, {}),
          lambda value: value["locuteur"])
    timed("speaker_embed_5s",
          lambda: speakers.embed(samples_5),
          lambda value: f"{len(value)}-dimensional embedding")

    timed("whisper_base_full_30s_cold",
          lambda: transcription.transcribe(decoded, "base", "fr", regions=speech_regions, live=False),
          lambda value: f"{len(value[0])} segments, language={value[1]}")
    timed("whisper_tiny_live_5s_cold",
          lambda: transcription.transcribe(samples_5, "tiny", "fr", regions=None, live=True),
          lambda value: f"{len(value[0])} segments, language={value[1]}")
    timed("whisper_tiny_live_5s_warm",
          lambda: transcription.transcribe(samples_5, "tiny", "fr", regions=None, live=True),
          lambda value: f"{len(value[0])} segments, language={value[1]}")
    timed("yamnet_30s_cold", lambda: sound_classifier.classify(decoded),
          lambda value: f"{len(value)} events")
    timed("yamnet_30s_warm", lambda: sound_classifier.classify(decoded),
          lambda value: f"{len(value)} events")

    from schemas import AnalysisOptions
    options = AnalysisOptions(stt=True, modele="base", langue="fr", classification=True)
    with tempfile.TemporaryDirectory(prefix="voicescope-benchmark-") as directory:
        os.environ["VOICESCOPE_DATA"] = directory
        import server
        from fastapi.testclient import TestClient

        server.store = speakers.ProfileStore(Path(directory) / "voices.json")
        timed("analysis_pipeline_30s", lambda: run_analysis(decoded, server.store, options),
              lambda value: f'{value["processing_seconds"]:.6f}s reported internally; warnings={value["warnings"]}')

        server.warm_models = lambda: None  # measure requests, not the background warm-up
        with TestClient(server.app, base_url="http://localhost", raise_server_exceptions=False) as client:
            timed(
                "analysis_api_request_30s",
                lambda: client.post(
                    "/api/analyse",
                    files={"audio": ("benchmark.wav", raw_30)},
                    data={"stt": "true", "modele": "base", "langue": "fr", "classification": "true"},
                ),
                lambda value: (
                    f"HTTP {value.status_code}: "
                    f"processing_seconds={value.json().get('processing_seconds')}, "
                    f"warnings={value.json().get('warnings')}"
                ),
            )
            timed(
                "live_api_request_5s",
                lambda: client.post(
                    "/api/transcription-live",
                    files={"audio": ("benchmark.wav", raw_5)},
                    data={"modele": "tiny", "langue": "fr"},
                ),
                lambda value: f"HTTP {value.status_code}: {value.text[:120]}",
            )

    print(json.dumps({"model_state_after": model_state(speakers, transcription, sound_classifier)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
