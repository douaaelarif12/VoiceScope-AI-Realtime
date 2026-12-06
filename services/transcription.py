"""One local Whisper model in memory, serialized CPU inference."""
import logging
import threading
import numpy as np

_lock = threading.RLock()
_model = None
_size = None
_backend = None
log = logging.getLogger("voicescope.transcription")


def language_options(language):
    """Map UI language choices to Whisper without hiding dialect limits."""
    if language == "darija":
        return "ar", "تفريغ بالدارجة المغربية كما نُطقت، دون ترجمة إلى العربية الفصحى."
    return (None if language == "auto" else language), None


def transcribe(wav, size="base", language="fr", regions=None, live=False):
    global _model, _size, _backend
    with _lock:
        if _model is None or _size != size:
            _model = None
            try:
                from faster_whisper import WhisperModel
                _model = WhisperModel(size, device="cpu", compute_type="int8")
                _backend = "faster-whisper"
            except (ImportError, OSError) as exc:
                log.warning("faster-whisper unavailable, using OpenAI Whisper: %s", exc)
                import whisper
                _model = whisper.load_model(size, device="cpu")
                _backend = "openai-whisper"
            _size = size
        requested, initial_prompt = language_options(language)
        # Transcribing each VAD region separately prevents Whisper from carrying
        # silence/noise or a previous speaker into the next phrase. The offsets
        # are restored below so the API keeps its original timeline contract.
        clip_timestamps = None
        if regions:
            valid = [(max(0.0, float(a)), min(len(wav) / 16000.0, float(b)))
                     for a, b in regions if float(b) - float(a) >= 0.1]
            if valid:
                # faster-whisper accepts all VAD intervals in one call and
                # keeps timestamps on the original recording timeline.
                clip_timestamps = [value for pair in valid for value in pair]
        if _backend == "faster-whisper":
            raw, info = _model.transcribe(
                wav,
                language=requested,
                initial_prompt=initial_prompt,
                vad_filter=not bool(clip_timestamps),
                clip_timestamps=clip_timestamps or "0",
                word_timestamps=True,
                beam_size=1 if live else 5,
                best_of=1 if live else 5,
                temperature=0.0,
                condition_on_previous_text=False,
                no_speech_threshold=0.6,
                compression_ratio_threshold=2.4,
                log_prob_threshold=-1.0,
            )
            rows = [{"debut":float(s.start), "fin":float(s.end), "texte":s.text.strip()}
                    for s in raw if s.text.strip()]
            detected = info.language
        else:
            clips = "0"
            if clip_timestamps:
                clips = ",".join(str(value) for value in clip_timestamps)
            result = _model.transcribe(
                np.asarray(wav, dtype=np.float32),
                language=requested,
                initial_prompt=initial_prompt,
                clip_timestamps=clips,
                fp16=False,
                verbose=False,
                beam_size=1 if live else 5,
                temperature=0.0,
                condition_on_previous_text=False,
            )
            rows = [{"debut":float(s["start"]), "fin":float(s["end"]), "texte":s["text"].strip()}
                    for s in result.get("segments", []) if s.get("text", "").strip()]
            detected = result.get("language")
        return rows, "darija" if language == "darija" else detected


def backend_name():
    return _backend or "chargement à la demande"
