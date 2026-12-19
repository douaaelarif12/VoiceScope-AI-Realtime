"""VoiceScope AI: local FastAPI service. Run one worker on loopback only."""
import json
import logging
import os
import threading
import time
import uuid
from collections import OrderedDict
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile, Depends
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, Field, ValidationError
from schemas import AnalysisOptions, AnalysisResult, Profile
from services.acoustics import MAX_BYTES, read_wav
from services import speakers
from services.speakers import ProfileStore, embed, embed_samples, identify, check_enrollment
from services.comparison import compare, session_names
from services.pipeline import analyse
from services import sound_classifier, transcription
from services.body_limit import BodyLimitMiddleware
from services.privacy import protect, unprotect
from services.vad import speech_regions, speech_audio
import numpy as np

BASE = Path(__file__).resolve().parent
store = ProfileStore(Path(os.getenv("VOICESCOPE_DATA", str(BASE/"data")))/"voices.json")
results = OrderedDict()
result_lock = threading.RLock()
work_lock = threading.Lock()
state_lock = threading.Lock()
storage_warnings = []
model_state = {"status": "idle", "models": {}, "startup_seconds": None, "checked_at": None}

log = logging.getLogger("voicescope")
log.setLevel(logging.INFO)
if not log.handlers:
    # uvicorn only configures its own loggers: without this handler the
    # MODEL_STARTUP line announced in DEMO.md was never printed.
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(levelname)s: %(name)s %(message)s"))
    log.addHandler(handler)
    log.propagate = False


@contextmanager
def exclusive(message):
    """One CPU-heavy job at a time: analysis, enrollment, live chunk or model check."""
    if not work_lock.acquire(blocking=False):
        raise HTTPException(409, message)
    try:
        yield
    finally:
        work_lock.release()


def _probe_audio(seconds):
    count = int(16000*seconds)
    time_axis = np.arange(count, dtype=np.float32)/16000
    envelope = .45 + .35*np.sin(2*np.pi*2.7*time_axis)
    signal = envelope*(
        .55*np.sin(2*np.pi*180*time_axis)
        + .3*np.sin(2*np.pi*360*time_axis)
        + .15*np.sin(2*np.pi*540*time_axis)
    )
    return np.asarray(signal, dtype=np.float32)


def _timed_stage(name, action, category="MODEL_PROBE"):
    started = time.perf_counter()
    try:
        value = action()
        elapsed = time.perf_counter()-started
        detail = value[1] if isinstance(value, tuple) and len(value) > 1 else None
        state = {"ok": True, "seconds": round(elapsed, 3)}
        if detail in ("silero", "webrtc"):
            state["method"] = detail
            if detail == "webrtc":
                state["degraded"] = True
                state["detail"] = "Silero indisponible ; WebRTC VAD de secours utilisé."
        log.info("%s stage=%s status=ok seconds=%.3f", category, name, elapsed)
        return value, state
    except Exception as exc:
        elapsed = time.perf_counter()-started
        state = {"ok": False, "seconds": round(elapsed, 3), "error": f"{type(exc).__name__}: {exc}"}
        log.exception("%s stage=%s status=failed seconds=%.3f", category, name, elapsed)
        return None, state


def _speaker_probe(wav):
    vector = embed(wav)
    expected = speakers.MODELS[speakers.current_model()]["dim"]
    if vector.shape != (expected,) or not np.isfinite(vector).all():
        raise RuntimeError("The speaker model returned an invalid embedding.")
    return vector


def probe_models(category="MODEL_PROBE"):
    """Load each model and run one inference on a synthetic signal.

    A successful probe means "the model loads and runs here", not "it is accurate".
    """
    audio = _probe_audio(5)
    probes = [
        ("vad", lambda: speech_regions(audio)),
        ("speaker", lambda: _speaker_probe(audio)),
        ("whisper_tiny", lambda: transcription.transcribe(audio, "tiny", "en", live=True)),
        ("whisper_base", lambda: transcription.transcribe(audio, "base", "en")),
        ("whisper_small", lambda: transcription.transcribe(audio, "small", "en")),
        ("yamnet", lambda: sound_classifier.classify(audio)),
    ]
    if transcription.darija_model_available():
        probes.insert(5, ("whisper_darija", lambda: transcription.transcribe(audio, "small", "darija")))
    statuses = {}
    for name, action in probes:
        statuses[name] = _timed_stage(name, action, category)[1]
    return statuses


def _models_ready(statuses):
    return bool(statuses) and all(state["ok"] and not state.get("degraded", False)
                                  for state in statuses.values())


def _record_probe(statuses, started):
    with state_lock:
        model_state.update(
            status="ready" if _models_ready(statuses) else "degraded",
            models=statuses,
            startup_seconds=round(time.perf_counter()-started, 3),
            checked_at=datetime.now(timezone.utc).isoformat(),
        )
    failed = [f"{name}: {state.get('error', state.get('detail', 'indisponible'))}"
              for name, state in statuses.items() if not state["ok"] or state.get("degraded")]
    if failed:
        log.error("DEMO BLOCKED OR DEGRADED: %s", "; ".join(failed))
    log.info("MODEL_STARTUP seconds=%.3f ready=%s", model_state["startup_seconds"], not failed)


def warm_models():
    """Background warm-up: the HTTP server answers immediately while models load."""
    started = time.perf_counter()
    with work_lock:
        with state_lock:
            model_state["status"] = "warming"
        statuses = probe_models("MODEL_LOAD")
        _record_probe(statuses, started)


def _quarantine(path, exc):
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = path.with_name(f"{path.stem}.illisible-{stamp}{path.suffix}")
    try:
        path.replace(target)
        moved = f" Fichier déplacé vers {target.name}."
    except OSError:
        moved = ""
    message = (f"{path.name} illisible ({type(exc).__name__}) : l'application démarre sans ces données."
               f"{moved} Cause fréquente : autre compte Windows ou autre PC (chiffrement DPAPI).")
    storage_warnings.append(message)
    log.error(message)


def load_storage():
    for loader, path in ((store.load, store.path), (load_results, history_path())):
        try:
            loader()
        except Exception as exc:
            _quarantine(path, exc)


@asynccontextmanager
async def lifespan(app):
    storage_warnings.clear()
    load_storage()
    threading.Thread(target=warm_models, name="voicescope-warmup", daemon=True).start()
    yield


app = FastAPI(title="VoiceScope AI", version="2.1.0", lifespan=lifespan)


def setting_list(name, default):
    return [value.strip() for value in os.getenv(name, ",".join(default)).split(",") if value.strip()]


app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=setting_list("VOICESCOPE_ALLOWED_HOSTS", ["localhost", "127.0.0.1"]),
)
app.add_middleware(BodyLimitMiddleware, max_bytes=MAX_BYTES+65536)


@app.middleware("http")
async def local_security(request, call_next):
    origin = request.headers.get("origin")
    allowed_origins = setting_list(
        "VOICESCOPE_ALLOWED_ORIGINS",
        ["http://localhost:8000", "http://127.0.0.1:8000", "http://localhost:5173", "http://127.0.0.1:5173"],
    )
    if origin and origin not in allowed_origins:
        return Response("Origine non autorisée", status_code=403)
    try:
        length = int(request.headers.get("content-length", "0"))
    except ValueError:
        return Response("Content-Length invalide", status_code=400)
    if length > MAX_BYTES+65536:
        return Response("Téléversement trop volumineux", status_code=413)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


def read_upload(upload, limit=MAX_BYTES):
    raw = upload.file.read(limit+1)
    if len(raw) > limit:
        raise HTTPException(413, "Fichier trop volumineux.")
    return raw


def history_path():
    return store.path.parent/"sessions.json"


def save_results(updated):
    """Persist history atomically; raises OSError/TypeError/ValueError on failure."""
    path = history_path()
    temporary = path.with_suffix(".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        raw = json.dumps(list(updated.values()), ensure_ascii=False).encode("utf-8")
        temporary.write_bytes(protect(raw))
        os.chmod(temporary, 0o600)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def commit_results(updated):
    try:
        save_results(updated)
    except (OSError, TypeError, ValueError) as exc:
        log.exception("Could not save analysis history")
        raise HTTPException(503, "Impossible de sauvegarder l'historique local.") from exc
    results.clear()
    results.update(updated)


def load_results():
    path = history_path()
    if not path.exists():
        with result_lock:
            results.clear()
        return
    stored = json.loads(unprotect(path.read_bytes()).decode("utf-8"))
    if not isinstance(stored, list) or len(stored) > 10:
        raise ValueError("Format ou taille d'historique invalide.")
    restored = OrderedDict()
    for item in stored:
        result = AnalysisResult.model_validate(item).model_dump()
        if result["id"] in restored:
            raise ValueError("Identifiant de séance dupliqué dans l'historique.")
        restored[result["id"]] = result
    with result_lock:
        results.clear()
        results.update(restored)


def decode(upload):
    try:
        return read_wav(read_upload(upload))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


def analysis_options(stt: bool=Form(True), modele: str=Form("base"), langue: str=Form("fr"),
                     fenetre: float=Form(3), seuil: float | None=Form(None), ecart: float | None=Form(None),
                     classification: bool=Form(True), sound_threshold: float=Form(.3),
                     moderate_dbfs: float=Form(-35), high_dbfs: float=Form(-20), alert_seconds: float=Form(3),
                     professeur: str | None=Form(None), classe: str | None=Form(None),
                     matiere: str | None=Form(None), salle: str | None=Form(None),
                     seance: str | None=Form(None)):
    try:
        return AnalysisOptions(**locals())
    except ValidationError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/etat")
def etat(verifier: bool=False):
    """Cached model status. ``verifier=true`` reruns one inference per model."""
    if verifier:
        started = time.perf_counter()
        with exclusive("Analyse, enregistrement ou préchauffage en cours : réessayer ensuite."):
            _record_probe(probe_models(), started)
    with state_lock:
        snapshot = json.loads(json.dumps(model_state))
    statuses = snapshot["models"]
    return {
        "pret": statuses.get("speaker", {}).get("ok", False),
        "stt_disponible": bool(statuses) and all(statuses.get(f"whisper_{size}", {}).get("ok") for size in ("tiny", "base", "small")),
        "classification_disponible": statuses.get("yamnet", {}).get("ok", False),
        "darija_specialise": transcription.darija_model_available()
        and statuses.get("whisper_darija", {}).get("ok", True),
        "voix": len(store.list()),
        "modele_vocal": speakers.MODELS[speakers.current_model()]["label"],
        "seuil_calibre": speakers.default_threshold(),
        "ecart_calibre": speakers.default_margin(),
        "secondes_profil": speakers.READY_SAMPLES*3,
        "mode": "analyse d'enregistrement",
        "model_status": transcription.backend_name(),
        "models": statuses,
        "ready": snapshot["status"] == "ready",
        "warming": snapshot["status"] in ("idle", "warming"),
        "status": snapshot["status"],
        "checked_at": snapshot["checked_at"],
        "startup_seconds": snapshot["startup_seconds"],
        "storage_warnings": list(storage_warnings),
    }


@app.get("/api/personnes", response_model=list[Profile])
def lister():
    return store.list()


@app.post("/api/personnes")
def ajouter(nom: str=Form(...), audio: UploadFile=File(...), consentement: bool=Form(False)):
    nom = nom.strip()
    if not nom or len(nom) > 40:
        raise HTTPException(400, "Nom requis, 40 caractères maximum.")
    if not consentement:
        raise HTTPException(400, "Le consentement explicite de la personne est requis pour créer une empreinte vocale.")
    wav = decode(audio)
    with exclusive("Une analyse ou le préchauffage des modèles est en cours : réessayer ensuite."):
        try:
            regions, _ = speech_regions(wav)
            speech = speech_audio(wav, regions)
            if len(speech) < speakers.MIN_ENROLL_SAMPLES:
                raise speakers.InsufficientSpeech(
                    f"Seulement {len(speech)/16000:.1f} s de parole détectée : il faut au moins 6 secondes "
                    "par enregistrement (10 à 15 secondes conseillées).")
            vectors = embed_samples(speech)
            check_enrollment(vectors, nom, store.templates(include_incomplete=True))
            store.merge({nom: {"echantillons": [vector.tolist() for vector in vectors],
                               "modele": speakers.current_model()}})
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:
            log.exception("Enrollment failed")
            raise HTTPException(503, "Modèle vocal indisponible ; vérifier SpeechBrain/ECAPA, le VAD et leurs dépendances.") from exc
    return {"nom": nom, "secondes": len(speech)/16000, "personnes": store.list()}


@app.delete("/api/personnes/{nom}", response_model=list[Profile])
def supprimer(nom: str):
    try:
        store.delete(nom)
    except KeyError as exc:
        raise HTTPException(404, "Profil introuvable.") from exc
    return store.list()


@app.get("/api/voix/export")
def exporter():
    with store.lock:
        return Response(json.dumps(store.voices, ensure_ascii=False), media_type="application/json",
                        headers={"Content-Disposition": 'attachment; filename="voices.json"'})


@app.post("/api/voix/import", response_model=list[Profile])
def importer(fichier: UploadFile=File(...)):
    try:
        store.merge(json.loads(read_upload(fichier, 2*1024*1024).decode("utf-8")))
    except (ValueError, TypeError, KeyError) as exc:
        raise HTTPException(400, "Fichier de profils invalide : "+str(exc)) from exc
    return store.list()


@app.post("/api/analyse", response_model=AnalysisResult)
def analyser(audio: UploadFile=File(...), options: AnalysisOptions=Depends(analysis_options)):
    with exclusive("Une analyse ou le préchauffage des modèles est déjà en cours."):
        wav = decode(audio)
        if len(wav) < 8000:
            raise HTTPException(400, "Enregistrement trop court (0,5 seconde minimum).")
        result = analyse(wav, store, options)
        result["id"] = str(uuid.uuid4())
        validated = AnalysisResult(**result).model_dump()
        with result_lock:
            updated = OrderedDict(results)
            updated[result["id"]] = validated
            while len(updated) > 10:
                updated.popitem(last=False)
            try:
                save_results(updated)
            except (OSError, TypeError, ValueError):
                # Never lose a finished analysis because the disk write failed.
                log.exception("Could not save analysis history")
                message = "Historique non sauvegardé sur disque : exporter ce résultat avant de fermer l'application."
                validated["warnings"].append(message)
                validated["avertissement"] = " ".join(validated["warnings"])
            results.clear()
            results.update(updated)
        return validated


# Live identification also uses the speech of the previous contiguous blocks
# (up to LIVE_CONTEXT_SECONDS): a 5 s block often holds under 1 s of speech,
# too little to decide. identify() still checks every 1.5 s sub-window, so a
# change of speaker inside this context gives "Inconnue", never a wrong name.
LIVE_CONTEXT_SECONDS = 4.0
live_context = {"fin": None, "parole": np.zeros(0, dtype=np.float32)}


def live_speech_with_context(wav, regions, offset):
    """Return (this block's speech, previous contiguous speech)."""
    contiguous = (live_context["fin"] is not None and offset > 0
                  and abs(offset - live_context["fin"]) < 0.25)
    previous = live_context["parole"] if contiguous else np.zeros(0, dtype=np.float32)
    current = speech_audio(wav, regions) if regions else np.zeros(0, dtype=np.float32)
    live_context["fin"] = offset + len(wav) / 16000
    live_context["parole"] = np.concatenate([previous, current])[-int(LIVE_CONTEXT_SECONDS * 16000):]
    return current, previous


def identify_live(current, previous, profiles, seuil, ecart):
    """The block alone first; with the previous speech only if that fails."""
    identity = identify(current, profiles, seuil, ecart)
    if identity["locuteur"] == speakers.UNKNOWN and len(previous):
        widened = identify(np.concatenate([previous, current]), profiles, seuil, ecart)
        if widened["locuteur"] != speakers.UNKNOWN:
            widened["raison"] = "décision prise avec les secondes de parole précédentes"
            return widened
    return identity


@app.post("/api/transcription-live")
def transcription_live(
    audio: UploadFile=File(...),
    modele: Literal["tiny", "base", "small"]=Form("tiny"),
    langue: Literal["fr", "en", "ar", "darija", "darija_fr", "es", "auto"]=Form("fr"),
    offset: float=Form(0, ge=0, le=300),
    seuil: float | None=Form(None, ge=0, le=1),
    ecart: float | None=Form(None, ge=0, le=1),
    provisoire: bool=Form(False),
):
    """Text of a live phrase. A draft (``provisoire``) skips speaker identification."""
    wav = decode(audio)
    if len(wav) < 8000:
        raise HTTPException(400, "Segment direct trop court (0,5 seconde minimum).")
    with exclusive("Une analyse ou le préchauffage est en cours : bloc direct ignoré."):
        try:
            regions, vad_method = speech_regions(wav)
            warnings = []
            if vad_method == "webrtc":
                warnings.append("Silero VAD indisponible : WebRTC VAD de secours utilisé.")
            if provisoire:
                rows, detected = transcription.transcribe(wav, modele, langue, regions=regions, live=True) if regions else ([], None)
                return {"langue": detected, "speaker": None,
                        "segments": [{"debut": s["debut"]+offset, "fin": s["fin"]+offset, "texte": s["texte"]} for s in rows]}
            current, previous = live_speech_with_context(wav, regions, offset)
            if not regions:
                response = {
                    "langue": langue if langue != "auto" else None,
                    "speaker": {"locuteur": speakers.UNKNOWN, "raison": "aucune parole détectée", "scores": None},
                    "segments": [],
                }
                if warnings:
                    response["warnings"] = warnings
                return response
            try:
                # Same rule as the final analysis: no hidden tolerance.
                identity = identify_live(current, previous, store.templates(), seuil, ecart)
            except Exception as exc:
                log.exception("Live speaker identification failed")
                identity = {"locuteur": speakers.UNKNOWN, "raison": "identification vocale indisponible", "scores": None}
                warnings.append(f"Identification vocale indisponible : {type(exc).__name__}.")
            segments, detected = transcription.transcribe(wav, modele, langue, regions=regions, live=True)
        except Exception as exc:
            log.exception("Live transcription failed")
            raise HTTPException(
                503, "Transcription directe indisponible ; vérifier le moteur Whisper et le modèle sélectionné.",
            ) from exc
    response = {
        "langue": detected,
        "speaker": identity,
        "segments": [
            {**segment, "debut": segment["debut"]+offset, "fin": segment["fin"]+offset,
             "locuteur": identity["locuteur"], "raison": identity["raison"], "scores": identity["scores"]}
            for segment in segments
        ],
    }
    if warnings:
        response["warnings"] = warnings
    return response


@app.get("/api/sessions")
def sessions():
    with result_lock:
        names = session_names(results.values())
        return [{"id": r["id"], "date": r["date"], "duree": r["duree"], "nom": names[r["id"]],
                 "personnes": [s["nom"] for s in r["statistics"]]} for r in reversed(results.values())]


@app.delete("/api/sessions")
def delete_all_sessions():
    with result_lock:
        commit_results(OrderedDict())
    return {"deleted": True}


def get_result(key):
    with result_lock:
        if key not in results:
            raise HTTPException(404, "Séance introuvable (supprimée ou sortie des dix dernières analyses).")
        return results[key]


@app.get("/api/sessions/{key}", response_model=AnalysisResult)
def session(key: str):
    return get_result(key)


class SessionContextUpdate(BaseModel):
    professeur: str | None = Field(None, max_length=80)
    classe: str | None = Field(None, max_length=80)
    matiere: str | None = Field(None, max_length=80)
    salle: str | None = Field(None, max_length=80)
    seance: str | None = Field(None, max_length=120)


@app.patch("/api/sessions/{key}/contexte", response_model=AnalysisResult)
def update_session_context(key: str, body: SessionContextUpdate):
    """Edit the class details of a saved analysis (used in reports)."""
    with result_lock:
        current = get_result(key)
        updated_result = json.loads(json.dumps(current))
        for field, value in body.model_dump().items():
            updated_result["options"][field] = (value or "").strip() or None
        validated = AnalysisResult(**updated_result).model_dump()
        updated = OrderedDict(results)
        updated[key] = validated
        commit_results(updated)
        return validated


@app.delete("/api/sessions/{key}")
def delete_session(key: str):
    with result_lock:
        get_result(key)
        updated = OrderedDict(results)
        del updated[key]
        commit_results(updated)
    return {"deleted": True}


@app.get("/api/sessions/{key}/export/{format}")
def export_result(key: str, format: Literal["json", "csv", "txt", "pdf"]):
    from services.reports import export
    try:
        content, mime = export(get_result(key), format)
    except ImportError as exc:
        raise HTTPException(503, "Dépendances PDF manquantes.") from exc
    return Response(content, media_type=mime, headers={"Content-Disposition": f'attachment; filename="voicescope-{key}.{format}"'})


def selected_results(ids):
    unique = list(dict.fromkeys(ids))
    if len(unique) < 2:
        raise HTTPException(422, "Choisissez au moins deux séances différentes.")
    return [get_result(key) for key in unique]


@app.get("/api/comparaison")
def compare_sessions(ids: list[str]=Query(..., max_length=10)):
    return compare(selected_results(ids))


@app.get("/api/comparaison/pdf")
def compare_sessions_pdf(ids: list[str]=Query(..., max_length=10)):
    try:
        from services.pdf_report import comparison_pdf
        content = comparison_pdf(selected_results(ids))
    except ImportError as exc:
        raise HTTPException(503, "Dépendances PDF manquantes.") from exc
    return Response(content, media_type="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="voicescope-comparaison.pdf"'})


DIST = BASE/"frontend"/"dist"
if DIST.exists():
    app.mount("/", StaticFiles(directory=DIST, html=True), name="ui")
