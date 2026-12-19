import math
import time
from datetime import datetime, timezone
from collections import defaultdict
from .acoustics import SR, analyse_frequency, alerts, dbfs
from . import speakers, transcription, vad, sound_classifier

UNKNOWN = speakers.UNKNOWN


def speaker_windows(start, end, size):
    """Split one VAD region into equal windows close to ``size`` seconds.

    Fixed-size slicing left short tails (e.g. 0.3 s) that could never be
    identified and inflated the unknown-speaker time. Equal splitting keeps every
    window between ``size`` and ``2 * size`` (or the whole region if shorter).
    """
    first, last = int(round(start*SR)), int(round(end*SR))
    length = last - first
    if length <= 0:
        return []
    count = max(1, int(length // int(size*SR)))
    edges = [first + round(i*length/count) for i in range(count+1)]
    return list(zip(edges[:-1], edges[1:]))


def attribute_phrase(item, rows, options, has_profiles, threshold=None, margin=None):
    """Strict phrase attribution: a name only if the averaged scores pass the
    rule AND no window under the phrase points to another enrolled person."""
    threshold = options.seuil if threshold is None else threshold
    margin = options.ecart if margin is None else margin
    overlaps = [r for r in rows if r["fin"] > item["debut"] and r["debut"] < item["fin"]]
    weighted_scores, score_weights = defaultdict(float), defaultdict(float)
    for row in overlaps:
        overlap_duration = max(0., min(row["fin"], item["fin"]) - max(row["debut"], item["debut"]))
        for name, score in (row["scores"] or {}).items():
            weighted_scores[name] += overlap_duration * score
            score_weights[name] += overlap_duration
    item["scores"] = {
        name: weighted_scores[name] / score_weights[name]
        for name in weighted_scores if score_weights[name]
    } or None
    if item["scores"]:
        item["locuteur"], item["raison"] = speakers.decision(item["scores"], threshold, margin)
        named = {row["locuteur"] for row in overlaps if row["locuteur"] != UNKNOWN}
        if item["locuteur"] != UNKNOWN and named - {item["locuteur"]}:
            item["locuteur"] = UNKNOWN
            item["raison"] = "phrase couvrant plusieurs voix (" + ", ".join(sorted(named)) + ") : attribution refusée"
        elif item["locuteur"] != UNKNOWN and not named:
            item["locuteur"] = UNKNOWN
            item["raison"] = "aucune fenêtre vocale de cette phrase n'est confirmée : attribution refusée"
        elif item["raison"] is None:
            item["raison"] = next((row["raison"] for row in overlaps
                                   if row["locuteur"] == item["locuteur"] and row["raison"]), None)
    else:
        item["locuteur"] = UNKNOWN
        if not has_profiles:
            item["raison"] = "aucun profil vocal enregistré"
        elif not overlaps:
            item["raison"] = "aucun segment vocal détecté par le VAD sous cette phrase"
        else:
            item["raison"] = "parole insuffisante pour comparer les profils"
    return item


def analyse(wav, store, options):
    started = time.perf_counter()
    acoustic = analyse_frequency(wav)
    clip_duration = len(wav)/SR
    warnings, transcript, detected = [], [], None
    try:
        regions, vad_method = vad.speech_regions(wav)
    except Exception:
        regions, vad_method = [], "indisponible"
        warnings.append("VAD indisponible : aucun temps de parole estimé sans détection vocale.")
    if vad_method == "webrtc":
        warnings.append("Silero VAD indisponible : WebRTC VAD de secours utilisé.")
    if options.stt and acoustic["dbfs"] > vad.SILENCE_DBFS:
        try:
            transcript, detected = transcription.transcribe(
                wav, options.modele, options.langue, regions=regions
            )
        except Exception:
            warnings.append("Transcription indisponible : vérifier le moteur Whisper et le téléchargement du modèle.")
    profiles = store.templates()
    threshold = options.seuil if options.seuil is not None else speakers.default_threshold()
    margin = options.ecart if options.ecart is not None else speakers.default_margin()
    incomplete = [p["nom"] for p in store.list() if not p["pret"]]
    if incomplete:
        warnings.append("Profils non utilisés (enregistrement incomplet ou ancien modèle vocal) : "
                        + ", ".join(incomplete) + ". Complétez-les dans Profils vocaux.")
    rows = []
    for a, b in regions:
        for start, end in speaker_windows(a, b, options.fenetre):
            try:
                identity = speakers.identify(wav[start:end], profiles, threshold, margin)
            except speakers.InsufficientSpeech:
                identity = {"locuteur": UNKNOWN, "raison": "parole insuffisante pour comparer les profils", "scores": None}
            except Exception:
                identity = {"locuteur": UNKNOWN, "raison": "modèle vocal indisponible", "scores": None}
                if "Reconnaissance vocale partiellement indisponible." not in warnings:
                    warnings.append("Reconnaissance vocale partiellement indisponible.")
            rows.append({"debut": start/SR, "fin": end/SR, "texte": "", "dbfs": dbfs(wav[start:end]), **identity})
    for item in transcript:
        item["debut"] = max(0., min(clip_duration, item["debut"]))
        item["fin"] = max(item["debut"], min(clip_duration, item["fin"]))
        attribute_phrase(item, rows, options, bool(profiles), threshold, margin)
        item["dbfs"] = dbfs(wav[int(item["debut"]*SR):int(item["fin"]*SR)])
    statistics = defaultdict(lambda: {"secondes": 0., "prises": 0, "energie": 0., "pic_dbfs": -120.})
    previous = None
    for r in rows:
        name = r["locuteur"]
        seconds = r["fin"]-r["debut"]
        statistics[name]["secondes"] += seconds
        # dBFS is logarithmic: compare linear power, then convert back to dBFS.
        statistics[name]["energie"] += seconds * (10 ** (r["dbfs"] / 10))
        statistics[name]["pic_dbfs"] = max(statistics[name]["pic_dbfs"], r["dbfs"])
        if previous is None or previous["locuteur"] != name or r["debut"]-previous["fin"] > .3:
            statistics[name]["prises"] += 1
        previous = r
    total = sum(v["secondes"] for v in statistics.values())
    total_energy = sum(v["energie"] for v in statistics.values())
    stats = []
    for name, value in statistics.items():
        avg_dbfs = 10 * math.log10(max(value["energie"] / max(value["secondes"], 1e-9), 1e-12))
        stats.append({"nom": name, "secondes": value["secondes"], "prises": value["prises"],
                      "participation": 100*value["secondes"]/total if total else 0,
                      "niveau_moyen_dbfs": avg_dbfs,
                      "pic_dbfs": value["pic_dbfs"],
                      "part_bruit": 100*value["energie"]/total_energy if total_energy else 0})
    known_stats = [s for s in stats if s["nom"] != UNKNOWN]
    bruit_principal = max(known_stats, key=lambda s: s["part_bruit"])["nom"] if known_stats else None
    events, classifier = [], "désactivé"
    if options.classification:
        try:
            events = sound_classifier.classify(wav, options.sound_threshold)
            classifier = sound_classifier.backend_label()
        except Exception:
            classifier = "indisponible"
            warnings.append("Classification indisponible : vérifier onnxruntime et le modèle YAMNet.")
    return {"date": datetime.now(timezone.utc).isoformat(), "duree": clip_duration,
            "langue": detected, "stt": detected is not None, "avertissement": " ".join(warnings) or None,
            "warnings": warnings, "segments": rows, "transcriptions": transcript,
            "niveaux": acoustic["niveaux"], "acoustics": acoustic, "statistics": stats,
            "events": events, "alerts": alerts(acoustic["niveaux"], options.high_dbfs, options.alert_seconds),
            "locuteur_bruit_principal": bruit_principal,
            "options": {**options.model_dump(), "seuil": threshold, "ecart": margin,
                        "modele_vocal": speakers.MODELS[speakers.current_model()]["label"]}, "profiles": store.list(), "vad": vad_method, "classifier": classifier,
            "processing_seconds": time.perf_counter()-started,
            "limitations": ["Seuil calibré sur des voix anglaises lues (LibriSpeech) : en classe (réverbération, distance, enfants), la voix est plus souvent marquée « Inconnue » ; une erreur de nom reste possible.",
                            "Pas de diarisation : quand deux voix se chevauchent ou se suivent dans une même fenêtre, le résultat est « Inconnue ».",
                            "dBFS numériques : aucune mesure dB SPL ; le niveau dépend du micro et de la distance.",
                            "L'énergie vocale par profil combine temps de parole et proximité du micro : indicateur, pas un jugement sur une personne.",
                            "Temps de parole estimé par VAD, participation incluant les voix inconnues."]}
