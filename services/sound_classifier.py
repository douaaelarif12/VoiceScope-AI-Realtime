"""YAMNet sound classification through ONNX Runtime (no TensorFlow).

The model is a tf2onnx conversion of Google's official YAMNet (AudioSet, 521
classes, Apache-2.0), downloaded once from a pinned revision and verified by
SHA-256. Labels come from the model's AudioSet class map bundled in
``services/assets``. Set ``YAMNET_ONNX`` to a local file to work fully offline.
"""
import csv
import hashlib
import logging
import os
import threading
import urllib.request
from pathlib import Path
import numpy as np
from .cache import model_cache_dir

log = logging.getLogger("voicescope.yamnet")
MODEL_REVISION = "ac2ca3bd45d12ec1f19f1144205ea529b4e9dedf"
MODEL_URL = f"https://huggingface.co/zeropointnine/yamnet-onnx/resolve/{MODEL_REVISION}/yamnet.onnx"
MODEL_SHA256 = "1510041dce24a2e9e84ec546807ac408ae496da6d1ed41bc3ccba649623f8e19"
LABELS_PATH = Path(__file__).resolve().parent/"assets"/"yamnet_class_map.csv"
HOP_SECONDS = .48
MAX_LABELS_PER_FRAME = 3

_lock = threading.Lock()
_session = None
_labels = None


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def model_path():
    configured = os.getenv("YAMNET_ONNX")
    if configured:
        return Path(configured)
    target = model_cache_dir()/"yamnet.onnx"
    if target.is_file() and _sha256(target) == MODEL_SHA256:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part")
    log.info("Téléchargement de YAMNet ONNX depuis %s", MODEL_URL)
    try:
        with urllib.request.urlopen(MODEL_URL, timeout=60) as response, open(partial, "wb") as out:
            while block := response.read(1 << 20):
                out.write(block)
        if _sha256(partial) != MODEL_SHA256:
            raise RuntimeError("Empreinte SHA-256 du modèle YAMNet inattendue ; fichier rejeté.")
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)
    return target


def load_labels():
    with open(LABELS_PATH, encoding="utf-8") as stream:
        labels = [row["display_name"] for row in csv.DictReader(stream)]
    if len(labels) != 521:
        raise RuntimeError("Table des classes AudioSet incomplète.")
    return labels


def _scores(wav):
    global _session, _labels
    with _lock:
        if _session is None:
            import onnxruntime as ort
            options = ort.SessionOptions()
            options.log_severity_level = 3
            _session = ort.InferenceSession(str(model_path()), options, providers=["CPUExecutionProvider"])
            _labels = load_labels()
        name = _session.get_inputs()[0].name
        return _session.run(None, {name: np.asarray(wav, dtype=np.float32)})[0]


def backend_label():
    return "YAMNet (ONNX)"


def classify(wav, threshold=.3):
    """Multi-label frame decisions merged into contiguous events.

    Each 0.48 s decision bin keeps up to three AudioSet classes whose score
    reaches ``threshold`` (so a knock under speech is not hidden by ``Speech``),
    or ``Inconnu`` when none does. Consecutive bins with the same category are
    merged; the event keeps its maximum score. Events may overlap in time.
    """
    scores = np.asarray(_scores(wav))
    duration = len(wav)/16000
    events, open_events = [], {}
    frames = [i for i in range(len(scores)) if i*HOP_SECONDS < duration]
    for i in frames:
        row = scores[i]
        start = i*HOP_SECONDS
        end = duration if i == frames[-1] else min(start+HOP_SECONDS, duration)
        ranked = np.argsort(row)[::-1][:MAX_LABELS_PER_FRAME]
        found = [(_labels[k], float(row[k])) for k in ranked if row[k] >= threshold]
        if not found:
            found = [("Inconnu", float(row[ranked[0]]))]
        current = set()
        for category, score in found:
            current.add(category)
            event = open_events.get(category)
            if event is not None and abs(event["fin"]-start) < 1e-6:
                event["fin"] = end
                event["score"] = max(event["score"], score)
            else:
                event = {"debut": start, "fin": end, "categorie": category, "score": score, "modele": "YAMNet"}
                events.append(event)
                open_events[category] = event
        for category in list(open_events):
            if category not in current:
                del open_events[category]
    events.sort(key=lambda e: (e["debut"], -e["score"]))
    return events
