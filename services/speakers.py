"""Speaker profiles and conservative cosine-similarity decisions.

Decision rule (identical for file analysis, live transcription and evaluation):
the best profile is named only if its score reaches the configured threshold
*and* beats the runner-up by at least the configured margin. Otherwise the voice
is reported as ``Inconnue`` with an explicit reason. There is no hidden tolerance.
"""
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
from .privacy import protect, unprotect

UNKNOWN = "Inconnue"
MAX_SAMPLES = 30
MIN_EMBED_SAMPLES = 8000          # 0.5 s at 16 kHz
CONSISTENCY_WINDOW = 24000        # 1.5 s sub-windows
MODEL_LOCK = threading.RLock()
_encoders = {}

# Speaker-embedding engines. ECAPA-TDNN (SpeechBrain, VoxCeleb, Apache-2.0) is
# the default; Resemblyzer (GE2E, 2019) remains available for old profiles.
MODELS = {
    "ecapa": {"dim": 192, "label": "ECAPA-TDNN (SpeechBrain)"},
    "resemblyzer": {"dim": 256, "label": "Resemblyzer (GE2E)"},
}
ECAPA_SOURCE = "speechbrain/spkrec-ecapa-voxceleb"
ECAPA_REVISION = "0f99f2d0ebe89ac095bcc5903c4dd8f72b367286"


def current_model():
    model = os.getenv("VOICESCOPE_SPEAKER_MODEL", "ecapa")
    if model not in MODELS:
        raise ValueError(f"Modèle vocal inconnu : {model}")
    return model


class InsufficientSpeech(ValueError):
    """Too little speech for a reliable embedding (not a model failure)."""


def get_encoder(model=None):
    model = model or current_model()
    with MODEL_LOCK:
        if model not in _encoders:
            if model == "resemblyzer":
                from resemblyzer import VoiceEncoder
                _encoders[model] = VoiceEncoder("cpu", verbose=False)
            else:
                import warnings
                from speechbrain.inference.speaker import EncoderClassifier
                from speechbrain.utils.fetching import LocalStrategy
                from .cache import model_cache_dir
                local = Path(os.getenv("VOICESCOPE_ECAPA") or model_cache_dir()/f"ecapa-voxceleb-{ECAPA_REVISION[:12]}")
                if not (local/"embedding_model.ckpt").exists():
                    from huggingface_hub import snapshot_download
                    snapshot_download(ECAPA_SOURCE, revision=ECAPA_REVISION, local_dir=str(local),
                                      allow_patterns=["hyperparams.yaml", "*.ckpt"])
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    _encoders[model] = EncoderClassifier.from_hparams(
                        source=str(local), savedir=str(local),
                        run_opts={"device": "cpu"}, local_strategy=LocalStrategy.NO_LINK,
                    )
        return _encoders[model]


def prep(wav):
    from resemblyzer import preprocess_wav
    return preprocess_wav(wav, source_sr=16000)


def _normalise(vector):
    vector = np.asarray(vector, dtype=np.float64).reshape(-1)
    return vector / max(np.linalg.norm(vector), 1e-9)


def _check_speech(wav):
    wav = np.asarray(wav, dtype=np.float32)
    rms = float(np.sqrt(np.mean(np.square(wav, dtype=np.float64)))) if len(wav) else 0.
    if len(wav) < MIN_EMBED_SAMPLES or rms < 1e-4:
        raise InsufficientSpeech("Parole insuffisante pour une empreinte.")
    return wav


def _fast_cpu():
    """ECAPA produces tiny (denormal) floats on CPU: flushing them to zero makes
    inference about 3x faster with identical results. The setting belongs to the
    current thread and web requests run in many threads: set it at every use."""
    import torch
    torch.set_flush_denormal(True)


def embed(wav, model=None):
    model = model or current_model()
    with MODEL_LOCK:
        if model == "resemblyzer":
            speech = prep(wav)
            if len(speech) < MIN_EMBED_SAMPLES:
                raise InsufficientSpeech("Parole insuffisante pour une empreinte.")
            return _normalise(get_encoder(model).embed_utterance(speech))
        import torch
        wav = _check_speech(wav)
        _fast_cpu()
        with torch.inference_mode():
            vector = get_encoder(model).encode_batch(torch.from_numpy(wav).unsqueeze(0))
        return _normalise(vector.numpy())


def embed_batch(clips, model=None, batch_size=32):
    """Embed many clips; equal-length clips are batched for ECAPA."""
    model = model or current_model()
    if model == "resemblyzer":
        return [embed(clip, model) for clip in clips]
    import torch
    out = [None]*len(clips)
    by_length = {}
    for index, clip in enumerate(clips):
        by_length.setdefault(len(clip), []).append(index)
    with MODEL_LOCK, torch.inference_mode():
        encoder = get_encoder(model)
        _fast_cpu()
        for indexes in by_length.values():
            for start in range(0, len(indexes), batch_size):
                part = indexes[start:start+batch_size]
                batch = torch.from_numpy(np.stack([_check_speech(clips[i]) for i in part]))
                vectors = encoder.encode_batch(batch).numpy().reshape(len(part), -1)
                for i, vector in zip(part, vectors):
                    out[i] = _normalise(vector)
    return out


def embed_samples(wav, model=None):
    if len(wav) < 48000:
        raise InsufficientSpeech("Au moins 3 secondes de parole requises ; enregistrez 10 à 15 secondes.")
    window = 3 * 16000
    clips = [wav[start:start + window] for start in range(0, len(wav) - window + 1, window)]
    return embed_batch(clips, model)


# Calibration measured by scripts/benchmark_speakers.py (see VALIDATION.md):
# "seuil" is chosen conservatively from LibriSpeech dev-clean (40 speakers,
# 3 s windows, 3 enrolled + 37 unknown); "plancher" is the minimum similarity
# each 1.5 s sub-window must keep with the whole-window identity; "coherence"
# rejects enrollment takes inconsistent with their own centroid.
CALIBRATION = {
    "ecapa": {"seuil": .55, "marge": .05, "plancher": .40, "coherence": .68},
    "resemblyzer": {"seuil": .80, "marge": .05, "plancher": .75, "coherence": .80},
}
MIN_DECISION_SAMPLES = 16000      # under 1 s of speech: always "Inconnue"
MIN_ENROLL_SAMPLES = 6 * 16000    # per recording, so the take can be self-checked
READY_SAMPLES = 4                 # 12 s of speech before a profile is used


def default_threshold(model=None):
    return CALIBRATION[model or current_model()]["seuil"]


def default_margin(model=None):
    return CALIBRATION[model or current_model()]["marge"]


def default_floor(model=None):
    return CALIBRATION[model or current_model()]["plancher"]


def decision(scores, threshold=None, margin=None):
    threshold = default_threshold() if threshold is None else threshold
    margin = default_margin() if margin is None else margin
    ranked = sorted((scores or {}).items(), key=lambda x: x[1], reverse=True)
    if not ranked:
        return UNKNOWN, "similarité insuffisante"
    best, score = ranked[0]
    if score < threshold:
        return UNKNOWN, f"similarité {score:.2f} inférieure au seuil {threshold:.2f}"
    if len(ranked) > 1 and score - ranked[1][1] < margin:
        return UNKNOWN, (
            f"scores trop proches entre {best} et {ranked[1][0]} "
            f"(écart {score - ranked[1][1]:.2f} < {margin:.2f}) : attribution refusée"
        )
    return best, None


def _profile_scores(vector, profiles):
    scores = {}
    for name, profile in profiles.items():
        samples = np.asarray(profile, dtype=float)
        if samples.ndim == 1:
            samples = samples.reshape(1, -1)
        samples = samples / np.maximum(np.linalg.norm(samples, axis=1, keepdims=True), 1e-9)
        similarities = samples @ vector
        nearest = float(np.max(similarities))
        centroid = samples.mean(axis=0)
        centroid /= max(np.linalg.norm(centroid), 1e-9)
        scores[name] = float(.7 * nearest + .3 * np.dot(centroid, vector))
    return scores


def identify(wav, profiles, threshold=None, margin=None):
    """Name a voice only when every check agrees; otherwise ``Inconnue``.

    1. at least 1 s of speech;
    2. the whole segment passes the threshold and margin;
    3. when 1.5 s sub-windows exist, none of them points to another enrolled
       person and each keeps the calibrated similarity floor with the person
       selected from the whole segment.
    """
    threshold = default_threshold() if threshold is None else threshold
    margin = default_margin() if margin is None else margin
    if not profiles:
        return {"locuteur": UNKNOWN, "raison": "aucun profil prêt", "scores": None}
    if len(wav) < MIN_DECISION_SAMPLES:
        return {"locuteur": UNKNOWN, "raison": "moins d'une seconde de parole : pas de décision", "scores": None}
    try:
        vectors = [embed(wav)]
    except InsufficientSpeech:
        return {"locuteur": UNKNOWN, "raison": "parole insuffisante pour comparer les profils", "scores": None}
    if len(wav) >= 2 * CONSISTENCY_WINDOW:
        parts = np.array_split(wav, len(wav) // CONSISTENCY_WINDOW)
        for part in parts:
            try:
                vectors.append(embed(part))
            except InsufficientSpeech:
                continue
    all_scores = [_profile_scores(v, profiles) for v in vectors]
    whole = all_scores[0]
    who, reason = decision(whole, threshold, margin)
    local_scores = all_scores[1:]
    local = [decision(s, threshold, margin)[0] for s in local_scores]
    if who != UNKNOWN and local:
        others = sorted({n for n in local if n not in (who, UNKNOWN)})
        if others:
            who, reason = UNKNOWN, f"plusieurs voix possibles dans le segment ({who}, {', '.join(others)}) : attribution refusée"
        else:
            floor = default_floor()
            weakest = min(scores.get(who, float("-inf")) for scores in local_scores)
            if weakest < floor:
                who, reason = UNKNOWN, (f"similarité locale {weakest:.2f} inférieure au plancher {floor:.2f} "
                                        ": attribution refusée")
    elif who != UNKNOWN:
        reason = "segment court : une seule mesure"
    return {"locuteur": who, "raison": reason, "scores": whole}


def check_enrollment(vectors, name, templates, model=None):
    """Reject takes that would make a profile unreliable. Returns None or raises ValueError."""
    model = model or current_model()
    vectors = np.asarray(vectors, dtype=float)
    if len(vectors) < 2:
        raise InsufficientSpeech("Au moins 6 secondes de parole par enregistrement ; enregistrez 10 à 15 secondes.")
    centroid = _normalise(vectors.mean(axis=0))
    coherence = CALIBRATION[model]["coherence"]
    if float(np.min(vectors @ centroid)) < coherence:
        raise ValueError("Enregistrement refusé : plusieurs voix ou trop de bruit détectés. "
                         "Une seule personne doit parler, au calme, près du micro.")
    threshold = default_threshold(model)
    key = next((n for n in templates if n.casefold() == name.casefold()), None)
    if key is not None:
        same = np.mean([_profile_scores(v, {key: templates[key]})[key] for v in vectors])
        if same < threshold:
            raise ValueError(f"Enregistrement refusé : cette voix ne ressemble pas assez au profil « {key} » "
                             f"(score {same:.2f} < {threshold:.2f}). Autre personne ou conditions trop différentes ?")
    for other, samples in templates.items():
        if other == key:
            continue
        score = np.mean([_profile_scores(v, {other: samples})[other] for v in vectors])
        if score >= threshold:
            raise ValueError(f"Enregistrement refusé : cette voix ressemble trop au profil « {other} » "
                             f"(score {score:.2f}). Même personne sous un autre nom ?")


class ProfileStore:
    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.RLock()
        self.voices = {}

    @staticmethod
    def validate(data):
        if not isinstance(data, dict):
            raise ValueError("Profils invalides.")
        names = set()
        for name, value in data.items():
            if not isinstance(name, str) or not name.strip() or name != name.strip() or len(name) > 40 or name.casefold() in names:
                raise ValueError("Noms invalides ou dupliqués.")
            if name.casefold() in (UNKNOWN.casefold(), "inconnu"):
                raise ValueError(f"« {UNKNOWN} » est un libellé réservé.")
            names.add(name.casefold())
            if not isinstance(value, dict):
                raise ValueError("Profil invalide.")
            model = value.get("modele", "resemblyzer")
            if model not in MODELS:
                raise ValueError("Modèle vocal du profil inconnu.")
            arr = np.asarray(value.get("echantillons", []), dtype=float)
            if arr.ndim != 2 or arr.shape[1] != MODELS[model]["dim"] or not 1 <= len(arr) <= MAX_SAMPLES or not np.isfinite(arr).all():
                raise ValueError(f"Empreintes invalides (1 à {MAX_SAMPLES} vecteurs de {MODELS[model]['dim']} valeurs pour {model}).")
            norms = np.linalg.norm(arr, axis=1)
            if not np.isfinite(norms).all() or np.any(norms < 1e-6):
                raise ValueError("Empreinte nulle.")
            if value.get("ajoute") is not None and not isinstance(value["ajoute"], str):
                raise ValueError("Date invalide.")
        return data

    def load(self):
        with self.lock:
            if self.path.exists():
                self.voices = self.validate(json.loads(unprotect(self.path.read_bytes()).decode("utf-8")))
            else:
                self.voices = {}

    def save(self, data):
        self.validate(data)
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            tmp = self.path.with_suffix(".tmp")
            try:
                tmp.write_bytes(protect(json.dumps(data, ensure_ascii=False).encode("utf-8")))
                os.chmod(tmp, 0o600)
                tmp.replace(self.path)
            finally:
                tmp.unlink(missing_ok=True)
            self.voices = data

    def merge(self, incoming):
        self.validate(incoming)
        with self.lock:
            updated = json.loads(json.dumps(self.voices))
            for name, value in incoming.items():
                model = value.get("modele", "resemblyzer")
                key = next((n for n in updated if n.casefold() == name.casefold()), name)
                entry = updated.setdefault(key, {"echantillons": [], "modele": model,
                                                 "ajoute": datetime.now(timezone.utc).isoformat()})
                if entry.get("modele", "resemblyzer") != model:
                    raise ValueError(f"Le profil « {key} » a été créé avec un autre modèle vocal : "
                                     "supprimez-le puis réenregistrez la personne.")
                entry["echantillons"].extend(value["echantillons"])
            self.save(updated)

    def delete(self, name):
        """Delete a profile, comparing names without case, like merge()."""
        with self.lock:
            key = next((n for n in self.voices if n.casefold() == name.strip().casefold()), None)
            if key is None:
                raise KeyError(name)
            self.save({n: v for n, v in self.voices.items() if n != key})

    def list(self):
        model = current_model()
        with self.lock:
            rows = []
            for n, v in sorted(self.voices.items()):
                count = len(v["echantillons"])
                compatible = v.get("modele", "resemblyzer") == model
                rows.append({"nom": n, "echantillons": count, "ajoute": v.get("ajoute"),
                             "modele": v.get("modele", "resemblyzer"), "compatible": compatible,
                             "pret": compatible and count >= READY_SAMPLES,
                             "secondes_manquantes": max(0, (READY_SAMPLES - count) * 3)})
            return rows

    def templates(self, include_incomplete=False):
        """Profiles usable by the current model (only complete ones by default)."""
        model = current_model()
        with self.lock:
            return {name: np.asarray(value["echantillons"], dtype=float)
                    for name, value in self.voices.items()
                    if value.get("modele", "resemblyzer") == model
                    and (include_incomplete or len(value["echantillons"]) >= READY_SAMPLES)}
