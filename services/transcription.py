"""Local Whisper models in memory, with serialized CPU inference."""
import logging
import os
import re
import threading
from pathlib import Path
import numpy as np
from .cache import model_cache_dir
from .compat import ensure_av_importable

_lock = threading.RLock()
_models = {}
_backends = {}
log = logging.getLogger("voicescope.transcription")
# Whisper only re-decodes a looping segment (compression ratio > 2.4) when
# higher temperatures are allowed. A single 0.0 accepted outputs such as
# "de l'esprit de l'esprit de l'esprit ...". Start greedy, then fall back.
TEMPERATURES = (0.0, 0.2, 0.4, 0.6, 0.8, 1.0)
# Live text must arrive quickly: one greedy pass, with a bounded length so an
# unfinished word cannot start a long loop (12 s measured for one phrase).
LIVE_TEMPERATURES = (0.0,)
# Whisper small fine-tuned on Moroccan Darija (DVoice), converted to
# CTranslate2 int8 by scripts/download_darija_model.py. Measured on 60 DVOICE
# test clips: WER 39.4 % vs 97.5 % for stock Whisper small (see VALIDATION.md).
DARIJA_REPO = "ayb98top/my-moroccan-darija-whisper"
DARIJA_REVISION = "205bf3442e86068ba4e094ae45c0c467c2856d9f"
DARIJA_KEY = "darija"
# Languages sent to the general model in "darija_fr"; everything else is Darija.
LATIN_LANGUAGES = {"fr", "en", "es"}


def darija_model_dir():
    return Path(os.getenv("VOICESCOPE_DARIJA_MODEL") or model_cache_dir() / f"whisper-darija-{DARIJA_REVISION[:12]}")


def darija_model_available():
    folder = darija_model_dir()
    return (folder / "model.bin").is_file() and (folder / "tokenizer.json").is_file()


_REPEAT = re.compile(r"(?<!\S)(\S.{0,58}?\S|\S)(?:[\s,.;:!?]+\1(?=[\s,.;:!?]|$)){2,}", re.IGNORECASE)


def collapse_repetitions(text):
    """Keep one copy of a phrase repeated 3+ times in a row and mark the cut."""
    previous = None
    while previous != text:
        previous = text
        text = _REPEAT.sub(lambda m: f"{m.group(1).strip()} […]", text)
    return text.strip()


DARIJA_FR_PROMPT = ("Cours en darija marocaine et en français, mélangés. "
                    "يالاه نبداو، واش فهمتو la leçon ? دابا غادي نديرو l'exercice.")


def language_options(language):
    """Map UI language choices to Whisper without hiding dialect limits.

    ``darija_fr`` is for Moroccan classrooms where speakers switch between
    Darija and French: Whisper detects the language of every VAD region
    (``multilingual``) instead of forcing one language on the whole file.
    """
    if language == "darija":
        return "ar", "تفريغ بالدارجة المغربية كما نُطقت، دون ترجمة إلى العربية الفصحى."
    if language == "darija_fr":
        return None, DARIJA_FR_PROMPT
    return (None if language == "auto" else language), None


def load_model(size="base"):
    with _lock:
        if size not in _models:
            try:
                # PyAV is only needed to decode files; arrays bypass it.
                ensure_av_importable()
                from faster_whisper import WhisperModel
                source = str(darija_model_dir()) if size == DARIJA_KEY else size
                model = WhisperModel(source, device="cpu", compute_type="int8")
                backend = "faster-whisper"
            except (ImportError, OSError, RuntimeError) as exc:
                log.warning("faster-whisper unavailable, using OpenAI Whisper: %s", exc)
                if size == DARIJA_KEY:
                    raise RuntimeError("Le modèle darija nécessite faster-whisper.") from exc
                import whisper
                model = whisper.load_model(size, device="cpu")
                backend = "openai-whisper"
            _models[size] = model
            _backends[size] = backend
        return _models[size], _backends[size]


def transcribe(wav, size="base", language="fr", regions=None, live=False):
    """Transcribe ``wav``; Darija modes use the specialised model when installed."""
    if language in ("darija", "darija_fr") and darija_model_available():
        if language == "darija":
            rows, _ = _transcribe(wav, DARIJA_KEY, "ar", None, regions, live)
            return rows, language
        return _transcribe_mixed(wav, size, regions, live), language
    requested, initial_prompt = language_options(language)
    rows, detected = _transcribe(wav, size, requested, initial_prompt, regions, live,
                                 multilingual=language == "darija_fr")
    if language in ("darija", "darija_fr"):
        return rows, language
    return rows, detected


def _transcribe_mixed(wav, size, regions, live):
    """Darija/French code-switching: route each speech region to the right model.

    The general Whisper model identifies the language of every VAD region;
    French/English/Spanish regions stay with it, all others go to the Darija
    model (whose tokenizer only knows Arabic script well).
    """
    total = len(wav) / 16000.0
    spans = [(max(0.0, float(a)), min(total, float(b))) for a, b in (regions or [(0.0, total)])
             if float(b) - float(a) >= 0.1]
    rows = []
    with _lock:
        general, backend = load_model(size)
        for start, end in spans:
            clip = wav[int(start * 16000):int(end * 16000)]
            lang = "ar"
            if backend == "faster-whisper":
                lang, _, _ = general.detect_language(audio=clip)
            if lang in LATIN_LANGUAGES:
                part, _ = _transcribe(wav, size, lang, None, [(start, end)], live)
            else:
                part, _ = _transcribe(wav, DARIJA_KEY, "ar", None, [(start, end)], live)
            rows.extend(part)
    return sorted(rows, key=lambda row: row["debut"])


def _transcribe(wav, size, requested, initial_prompt, regions, live, multilingual=False):
    with _lock:
        model, backend = load_model(size)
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
        if backend == "faster-whisper":
            raw, info = model.transcribe(
                wav,
                language=requested,
                initial_prompt=initial_prompt,
                multilingual=multilingual,
                vad_filter=not bool(clip_timestamps),
                clip_timestamps=clip_timestamps or "0",
                # Word timings are never displayed; skipping them saves CPU.
                word_timestamps=False,
                beam_size=1 if live else 5,
                best_of=1 if live else 5,
                temperature=LIVE_TEMPERATURES if live else TEMPERATURES,
                no_repeat_ngram_size=0 if live else 4,
                max_new_tokens=min(200, 30 + int(15 * len(wav) / 16000)) if live else None,
                condition_on_previous_text=False,
                no_speech_threshold=0.6,
                compression_ratio_threshold=2.4,
                log_prob_threshold=-1.0,
            )
            rows = [{"debut":float(s.start), "fin":float(s.end), "texte":collapse_repetitions(s.text)}
                    for s in raw if s.text.strip()]
            detected = info.language
        else:
            clips = "0"
            if clip_timestamps:
                clips = ",".join(str(value) for value in clip_timestamps)
            result = model.transcribe(
                np.asarray(wav, dtype=np.float32),
                language=requested,
                initial_prompt=initial_prompt,
                clip_timestamps=clips,
                fp16=False,
                verbose=False,
                beam_size=1 if live else 5,
                temperature=LIVE_TEMPERATURES if live else TEMPERATURES,
                compression_ratio_threshold=2.4,
                logprob_threshold=-1.0,
                no_speech_threshold=0.6,
                condition_on_previous_text=False,
            )
            rows = [{"debut":float(s["start"]), "fin":float(s["end"]), "texte":collapse_repetitions(s["text"])}
                    for s in result.get("segments", []) if s.get("text", "").strip()]
            detected = result.get("language")
        return rows, detected


def backend_name():
    with _lock:
        return dict(_backends)


def loaded_sizes():
    with _lock:
        return tuple(_models)
