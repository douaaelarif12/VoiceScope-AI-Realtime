"""Prefer Silero ONNX VAD and fall back to WebRTC VAD on restricted Windows."""
import logging
import numpy as np
from .acoustics import SR, dbfs
from .compat import ensure_av_importable

log = logging.getLogger("voicescope.vad")
SILENCE_DBFS = -75


def _webrtc_regions(wav):
    import webrtcvad

    frame_samples = int(SR * 0.03)
    pcm = (np.clip(np.asarray(wav, dtype=np.float32), -1, 1) * 32767).astype("<i2")
    detector = webrtcvad.Vad(2)
    flags = []
    for start in range(0, len(pcm) - frame_samples + 1, frame_samples):
        frame = pcm[start:start + frame_samples].tobytes()
        flags.append(detector.is_speech(frame, SR))

    regions = []
    start_frame = None
    silent_frames = 0
    for index, speech in enumerate(flags):
        if speech:
            if start_frame is None:
                start_frame = index
            silent_frames = 0
        elif start_frame is not None:
            silent_frames += 1
            if silent_frames >= 10:
                end_frame = index - silent_frames + 1
                if end_frame - start_frame >= 8:
                    regions.append((max(0, start_frame * 0.03 - 0.05), min(len(wav) / SR, end_frame * 0.03 + 0.05)))
                start_frame = None
                silent_frames = 0
    if start_frame is not None:
        end_frame = len(flags)
        if end_frame - start_frame >= 8:
            regions.append((max(0, start_frame * 0.03 - 0.05), len(wav) / SR))
    return regions, "webrtc"


def _silero_regions(wav):
    ensure_av_importable()
    from faster_whisper.vad import get_speech_timestamps, VadOptions
    parts = get_speech_timestamps(
        np.asarray(wav, dtype=np.float32),
        VadOptions(min_speech_duration_ms=250, min_silence_duration_ms=300, speech_pad_ms=50),
        sampling_rate=SR,
    )
    return [(part["start"]/SR, part["end"]/SR) for part in parts], "silero"


def speech_regions(wav):
    if dbfs(wav) <= SILENCE_DBFS:
        return [], "silence"
    try:
        return _silero_regions(wav)
    except Exception as exc:
        log.warning("Silero VAD unavailable; using WebRTC VAD fallback: %s", exc)
        return _webrtc_regions(wav)


def speech_audio(wav, regions):
    """Concatenate VAD regions (used for enrollment and live identification)."""
    if not regions:
        return np.array([], dtype=np.float32)
    return np.concatenate([wav[int(a*SR):int(b*SR)] for a, b in regions]).astype(np.float32)
