"""VoiceScope AI: local FastAPI service. Run one worker on loopback only."""
import json
import logging
import os
import threading
import time
import uuid
from collections import OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, Depends
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import ValidationError
from schemas import AnalysisOptions, AnalysisResult, Profile
from services.acoustics import MAX_BYTES, analyse_frequency, read_wav
from services.speakers import ProfileStore, embed, embed_samples, identify
from services.pipeline import analyse
from services import sound_classifier, transcription
from services.body_limit import BodyLimitMiddleware
from services.privacy import protect, unprotect
from services.vad import speech_regions
import numpy as np

BASE = Path(__file__).resolve().parent
store = ProfileStore(Path(os.getenv("VOICESCOPE_DATA", str(BASE/"data")))/"voices.json")
results = OrderedDict()
result_lock = threading.RLock()
work_lock = threading.Lock()
log = logging.getLogger("voicescope")
log.setLevel(logging.INFO)
startup_seconds = None
warm_latency = {}


def configure_model_cache():
    local_app_data = os.getenv("LOCALAPPDATA")
    if not local_app_data:
        local_app_data = str(Path.home()/"AppData"/"Local")
    cache = Path(local_app_data)/"VoiceScope"/"tfhub-cache"
    cache.mkdir(parents=True, exist_ok=True)
    os.environ["TFHUB_CACHE_DIR"] = str(cache)
    return cache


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


def _timed_stage(name, action, category="STARTUP"):
    started = time.perf_counter()
    try:
        value = action()
        elapsed = time.perf_counter()-started
        detail = value[1] if isinstance(value, tuple) and len(value) > 1 else None
        state = {"ok":True, "seconds":round(elapsed, 3)}
        if detail in ("silero", "webrtc"):
            state["method"] = detail
            if detail == "webrtc":
                state["degraded"] = True
                state["detail"] = "Silero indisponible; WebRTC VAD de secours utilisé."
        log.info("%s stage=%s status=ok seconds=%.3f%s",
                 category, name, elapsed,
                 f" method={detail}" if detail in ("silero", "webrtc") else "")
        return value, state
    except Exception as exc:
        elapsed = time.perf_counter()-started
        state = {
            "ok":False,
            "seconds":round(elapsed, 3),
            "error":f"{type(exc).__name__}: {exc}",
        }
        log.exception("%s stage=%s status=failed seconds=%.3f", category, name, elapsed)
        return None, state


def _speaker_probe(wav):
    vector = embed(wav)
    if vector.shape != (256,) or not np.isfinite(vector).all():
        raise RuntimeError("Resemblyzer returned an invalid embedding.")
    return vector


def _warm_file_analysis(wav):
    result = analyse(
        wav, store, AnalysisOptions.model_validate({"modele":"base", "classification":True})
    )
    if result["warnings"]:
        raise RuntimeError("; ".join(result["warnings"]))
    return result


def warm_models():
    global startup_seconds, warm_latency
    started = time.perf_counter()
    live_audio = _probe_audio(5)
    file_audio = _probe_audio(30)
    cold_stages = [
        ("vad", lambda: speech_regions(live_audio)),
        ("speaker", lambda: _speaker_probe(live_audio)),
        ("whisper_tiny", lambda: transcription.transcribe(live_audio, "tiny", "en", live=True)),
        ("whisper_base", lambda: transcription.transcribe(file_audio, "base", "en")),
        ("whisper_small", lambda: transcription.transcribe(file_audio, "small", "en")),
        ("yamnet", lambda: sound_classifier.classify(file_audio)),
    ]
    statuses = {}
    for name, action in cold_stages:
        _, state = _timed_stage(name, action, "MODEL_LOAD")
        statuses[name] = state

    scenarios = {
        "live_5s": [
            ("vad", lambda: speech_regions(live_audio)),
            ("speaker_embedding", lambda: _speaker_probe(live_audio)),
            ("whisper_tiny", lambda: transcription.transcribe(live_audio, "tiny", "en", live=True)),
        ],
        "file_30s": [
            ("acoustics", lambda: analyse_frequency(file_audio)),
            ("vad", lambda: speech_regions(file_audio)),
            ("speaker_embedding_3s", lambda: _speaker_probe(file_audio[:48000])),
            ("whisper_base", lambda: transcription.transcribe(file_audio, "base", "en")),
            ("whisper_small", lambda: transcription.transcribe(file_audio, "small", "en")),
            ("yamnet", lambda: sound_classifier.classify(file_audio)),
            ("full_analysis", lambda: _warm_file_analysis(file_audio)),
        ],
    }
    measured = {}
    for scenario, stages in scenarios.items():
        measured[scenario] = {}
        for name, action in stages:
            _, state = _timed_stage(f"{scenario}.{name}", action, "WARM")
            measured[scenario][name] = state
    warm_latency = measured
    startup_seconds = round(time.perf_counter()-started, 3)
    failed = [
        f"{name}: {state.get('error', state.get('detail', 'unavailable'))}"
        for name, state in statuses.items()
        if not state["ok"] or state.get("degraded")
    ]
    failed.extend(
        f"{scenario}.{name}: {state.get('error', state.get('detail', 'unavailable'))}"
        for scenario, stages in measured.items()
        for name, state in stages.items()
        if not state["ok"] or state.get("degraded")
    )
    if failed:
        log.error("DEMO BLOCKED OR DEGRADED: %s", "; ".join(failed))
    log.info("MODEL_STARTUP seconds=%.3f cache=%s ready=%s",
             startup_seconds, os.environ.get("TFHUB_CACHE_DIR"), not failed)


def probe_models():
    audio = _probe_audio(5)
    probes = [
        ("vad", lambda: speech_regions(audio)),
        ("speaker", lambda: _speaker_probe(audio)),
        ("whisper_tiny", lambda: transcription.transcribe(audio, "tiny", "en", live=True)),
        ("whisper_base", lambda: transcription.transcribe(audio, "base", "en")),
        ("whisper_small", lambda: transcription.transcribe(audio, "small", "en")),
        ("yamnet", lambda: sound_classifier.classify(audio)),
    ]
    statuses = {}
    for name, action in probes:
        _, state = _timed_stage(name, action, "MODEL_PROBE")
        statuses[name] = state
    return statuses


def _models_ready(statuses):
    return all(state["ok"] and not state.get("degraded", False)
               for state in statuses.values())

@asynccontextmanager
async def lifespan(app):
    cache = configure_model_cache()
    store.load()
    load_results()
    log.info("TFHUB_CACHE_DIR=%s", cache)
    warm_models()
    yield

app = FastAPI(title="VoiceScope AI",version="2.0.0",lifespan=lifespan)
def setting_list(name, default):
    return [value.strip() for value in os.getenv(name, ",".join(default)).split(",") if value.strip()]

app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=setting_list("VOICESCOPE_ALLOWED_HOSTS", ["localhost","127.0.0.1","testserver"]),
)
app.add_middleware(BodyLimitMiddleware,max_bytes=MAX_BYTES+65536)

@app.middleware("http")
async def local_security(request, call_next):
    origin = request.headers.get("origin")
    allowed_origins = setting_list(
        "VOICESCOPE_ALLOWED_ORIGINS",
        ["http://localhost:8000","http://127.0.0.1:8000","http://localhost:5173","http://127.0.0.1:5173"],
    )
    if origin and origin not in allowed_origins:
        return Response("Origine non autorisée",status_code=403)
    try:
        length = int(request.headers.get("content-length","0"))
    except ValueError:
        return Response("Content-Length invalide",status_code=400)
    if length > MAX_BYTES+65536:
        return Response("Téléversement trop volumineux",status_code=413)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response

def read_upload(upload, limit=MAX_BYTES):
    raw = upload.file.read(limit+1)
    if len(raw)>limit:
        raise HTTPException(413,"Fichier trop volumineux.")
    return raw

def history_path():
    return store.path.parent/"sessions.json"

def save_results(updated):
    path = history_path()
    temporary = path.with_suffix(".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        raw = json.dumps(list(updated.values()),ensure_ascii=False).encode("utf-8")
        temporary.write_bytes(protect(raw))
        os.chmod(temporary,0o600)
        temporary.replace(path)
    except (OSError,TypeError,ValueError) as exc:
        log.exception("Could not save analysis history")
        raise HTTPException(503,"Impossible de sauvegarder l'historique local.") from exc
    finally:
        temporary.unlink(missing_ok=True)

def load_results():
    path = history_path()
    if not path.exists():
        with result_lock:
            results.clear()
        return
    try:
        stored = json.loads(unprotect(path.read_bytes()).decode("utf-8"))
        if not isinstance(stored,list) or len(stored)>10:
            raise ValueError("Format ou taille d'historique invalide.")
        restored = OrderedDict()
        for item in stored:
            result = AnalysisResult.model_validate(item).model_dump()
            if result["id"] in restored:
                raise ValueError("Identifiant de séance dupliqué dans l'historique.")
            restored[result["id"]] = result
    except Exception as exc:
        log.exception("Could not load analysis history from %s",path)
        raise RuntimeError(f"Historique local illisible : {path}") from exc
    with result_lock:
        results.clear()
        results.update(restored)

def decode(upload):
    try:
        return read_wav(read_upload(upload))
    except ValueError as exc:
        raise HTTPException(400,str(exc)) from exc

def analysis_options(stt: bool=Form(True),modele: str=Form("base"),langue: str=Form("fr"),
                     fenetre: float=Form(3),seuil: float=Form(.68),ecart: float=Form(.05),
                     classification: bool=Form(True),sound_threshold: float=Form(.3),
                     moderate_dbfs: float=Form(-35),high_dbfs: float=Form(-20),alert_seconds: float=Form(3),
                     professeur: str | None=Form(None),classe: str | None=Form(None),
                     matiere: str | None=Form(None),salle: str | None=Form(None),
                     seance: str | None=Form(None)):
    try:
        return AnalysisOptions(**locals())
    except ValidationError as exc:
        raise HTTPException(422,str(exc)) from exc

@app.get("/api/etat")
def etat():
    statuses = probe_models()
    return {
        "pret":statuses["speaker"]["ok"],
        "stt_disponible":all(statuses[f"whisper_{size}"]["ok"] for size in ("tiny", "base", "small")),
        "classification_disponible":statuses["yamnet"]["ok"],
        "voix":len(store.list()),
        "mode":"analyse d'enregistrement",
        "model_status":transcription.backend_name(),
        "models":statuses,
        "ready":_models_ready(statuses),
        "startup_seconds":startup_seconds,
        "warm_latency":warm_latency,
    }

@app.get("/api/personnes",response_model=list[Profile])
def lister():
    return store.list()

@app.post("/api/personnes")
def ajouter(nom: str=Form(...),audio: UploadFile=File(...)):
    nom = nom.strip()
    if not nom or len(nom)>40:
        raise HTTPException(400,"Nom requis, 40 caractères maximum.")
    wav = decode(audio)
    try:
        regions, _ = speech_regions(wav)
        speech = np.concatenate([wav[int(a*16000):int(b*16000)] for a,b in regions]) if regions else np.array([],dtype=np.float32)
        vectors = embed_samples(speech)
        store.merge({nom:{"echantillons":[vector.tolist() for vector in vectors]}})
    except ValueError as exc:
        raise HTTPException(400,str(exc)) from exc
    except Exception as exc:
        log.exception("Enrollment failed")
        raise HTTPException(503,"Modèle vocal indisponible ; vérifier Resemblyzer, faster-whisper (VAD) et leurs dépendances.") from exc
    return {"nom":nom,"secondes":len(speech)/16000,"personnes":store.list()}

@app.delete("/api/personnes/{nom}",response_model=list[Profile])
def supprimer(nom: str):
    with store.lock:
        if nom not in store.voices:
            raise HTTPException(404,"Profil introuvable.")
        store.save({n:v for n,v in store.voices.items() if n!=nom})
    return store.list()

@app.get("/api/voix/export")
def exporter():
    with store.lock:
        return Response(json.dumps(store.voices,ensure_ascii=False),media_type="application/json",
                        headers={"Content-Disposition":'attachment; filename="voices.json"'})

@app.post("/api/voix/import",response_model=list[Profile])
def importer(fichier: UploadFile=File(...)):
    try:
        store.merge(json.loads(read_upload(fichier,2*1024*1024).decode("utf-8")))
    except (ValueError,TypeError,KeyError) as exc:
        raise HTTPException(400,"Fichier de profils invalide : "+str(exc)) from exc
    return store.list()

@app.post("/api/analyse",response_model=AnalysisResult)
def analyser(audio: UploadFile=File(...),options: AnalysisOptions=Depends(analysis_options)):
    if not work_lock.acquire(blocking=False):
        raise HTTPException(409,"Une analyse est déjà en cours.")
    try:
        wav = decode(audio)
        if len(wav)<8000:
            raise HTTPException(400,"Enregistrement trop court (0,5 seconde minimum).")
        result = analyse(wav,store,options)
        result["id"] = str(uuid.uuid4())
        validated = AnalysisResult(**result).model_dump()
        with result_lock:
            updated = OrderedDict(results)
            updated[result["id"]] = validated
            while len(updated)>10:
                updated.popitem(last=False)
            save_results(updated)
            results.clear()
            results.update(updated)
        return validated
    finally:
        work_lock.release()

@app.post("/api/transcription-live")
def transcription_live(
    audio: UploadFile=File(...),
    modele: Literal["tiny","base","small"]=Form("base"),
    langue: Literal["fr","en","ar","darija","es","auto"]=Form("fr"),
    offset: float=Form(0,ge=0,le=300),
    seuil: float=Form(.68,ge=0,le=1),
    ecart: float=Form(.05,ge=0,le=1),
):
    wav = decode(audio)
    if len(wav)<8000:
        raise HTTPException(400,"Segment direct trop court (0,5 seconde minimum).")
    try:
        regions, vad_method = speech_regions(wav)
        warnings = []
        if vad_method == "webrtc":
            warnings.append("Silero VAD indisponible : WebRTC VAD de secours utilisé.")
        if not regions:
            response = {
                "langue":langue if langue != "auto" else None,
                "speaker":{"locuteur":"Inconnue","raison":"aucune parole détectée","scores":None},
                "segments":[],
            }
            if warnings:
                response["warnings"] = warnings
            return response
        speech = np.concatenate([
            wav[int(start*16000):int(end*16000)] for start,end in regions
        ])
        try:
            identity = identify(
                speech, store.templates(), seuil, ecart, threshold_tolerance=0
            )
        except Exception as exc:
            log.exception("Live speaker identification failed")
            identity = {
                "locuteur":"Inconnu",
                "raison":"identification vocale indisponible",
                "scores":None,
            }
            warnings.append(f"Identification vocale indisponible : {type(exc).__name__}.")
        if identity["locuteur"] == "Inconnu":
            identity["locuteur"] = "Inconnue"
        segments, detected = transcription.transcribe(
            wav, modele, langue, regions=regions, live=True
        )
    except Exception as exc:
        log.exception("Live transcription failed")
        raise HTTPException(
            503,
            "Transcription directe indisponible ; vérifier le moteur Whisper et le modèle sélectionné.",
        ) from exc
    response = {
        "langue":detected,
        "speaker":identity,
        "segments":[
            {
                **segment,
                "debut":segment["debut"]+offset,
                "fin":segment["fin"]+offset,
                "locuteur":identity["locuteur"],
                "raison":identity["raison"],
                "scores":identity["scores"],
            }
            for segment in segments
        ],
    }
    if warnings:
        response["warnings"] = warnings
    return response

@app.get("/api/sessions")
def sessions():
    with result_lock:
        return [{"id":r["id"],"date":r["date"],"duree":r["duree"]} for r in reversed(results.values())]

def get_result(key):
    with result_lock:
        if key not in results:
            raise HTTPException(404,"Séance expirée ou introuvable (historique en mémoire).")
        return results[key]

@app.get("/api/sessions/{key}",response_model=AnalysisResult)
def session(key: str):
    return get_result(key)

@app.delete("/api/sessions/{key}")
def delete_session(key: str):
    with result_lock:
        get_result(key)
        updated = OrderedDict(results)
        del updated[key]
        save_results(updated)
        results.clear()
        results.update(updated)
    return {"deleted":True}

@app.get("/api/sessions/{key}/export/{format}")
def export_result(key: str,format: Literal["json","csv","txt","pdf"]):
    from services.reports import export
    try:
        content, mime = export(get_result(key),format)
    except ImportError as exc:
        raise HTTPException(503,"Dépendances PDF manquantes.") from exc
    return Response(content,media_type=mime,headers={"Content-Disposition":f'attachment; filename="voicescope-{key}.{format}"'})

DIST = BASE/"frontend"/"dist"
if DIST.exists():
    app.mount("/",StaticFiles(directory=DIST,html=True),name="ui")
