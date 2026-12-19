import io
import numpy as np
import pytest
import soundfile as sf
from services.acoustics import read_wav, analyse_frequency, dbfs, alerts
from services.speakers import decision, identify, ProfileStore
from services.transcription import language_options

def wav_bytes(data, sr=16000):
    stream=io.BytesIO()
    sf.write(stream,data,sr,format="WAV",subtype="FLOAT")
    return stream.getvalue()

def test_darija_uses_arabic_whisper_with_moroccan_context():
    language,prompt=language_options("darija")
    assert language=="ar"
    assert "الدارجة المغربية" in prompt

def test_darija_modes_use_specialised_model_when_installed(monkeypatch):
    from services import transcription as tr
    calls=[]
    monkeypatch.setattr(tr,"darija_model_available",lambda:True)
    def fake(wav,size,requested,prompt,regions,live,multilingual=False):
        calls.append((size,requested,prompt,regions))
        return [{"debut":regions[0][0] if regions else 0.,"fin":1.,"texte":size}],requested
    monkeypatch.setattr(tr,"_transcribe",fake)
    class General:
        def detect_language(self,audio):return ("fr" if len(audio)<16000*1.5 else "ar"),.9,[]
    monkeypatch.setattr(tr,"load_model",lambda size:(General(),"faster-whisper"))
    wav=np.zeros(16000*5,dtype=np.float32)
    rows,lang=tr.transcribe(wav,"small","darija",regions=[(0.,2.)])
    assert lang=="darija" and calls[-1][:3]==(tr.DARIJA_KEY,"ar",None)
    calls.clear()
    rows,lang=tr.transcribe(wav,"small","darija_fr",regions=[(0.,1.),(2.,4.)])
    assert lang=="darija_fr"
    assert [(c[0],c[1]) for c in calls]==[("small","fr"),(tr.DARIJA_KEY,"ar")]
    assert [r["debut"] for r in rows]==[0.,2.]

def test_darija_falls_back_to_stock_whisper_without_model(monkeypatch):
    from services import transcription as tr
    monkeypatch.setattr(tr,"darija_model_available",lambda:False)
    seen={}
    def fake(wav,size,requested,prompt,regions,live,multilingual=False):
        seen.update(size=size,requested=requested,multilingual=multilingual);return [],"ar"
    monkeypatch.setattr(tr,"_transcribe",fake)
    assert tr.transcribe(np.zeros(16000,dtype=np.float32),"small","darija_fr")[1]=="darija_fr"
    assert seen=={"size":"small","requested":None,"multilingual":True}

def test_darija_french_mix_detects_language_per_region():
    language,prompt=language_options("darija_fr")
    assert language is None
    assert "français" in prompt and "دابا" in prompt

@pytest.mark.parametrize("raw",[b"",b"not audio",wav_bytes(np.zeros(0))])
def test_invalid_audio(raw):
    with pytest.raises(ValueError): read_wav(raw)

def test_stereo_resampling():
    t=np.arange(48000)/48000
    x=np.column_stack([.5*np.sin(2*np.pi*440*t)]*2)
    y=read_wav(wav_bytes(x,48000))
    assert y.shape==(16000,)
    assert analyse_frequency(y)["dominant_hz"]==pytest.approx(440,abs=1)

@pytest.mark.parametrize("x",[np.array([np.nan]),np.array([np.inf]),np.array([2.])])
def test_bad_samples(x):
    with pytest.raises(ValueError): read_wav(wav_bytes(x))

def test_fft_stft_and_dbfs():
    x=.5*np.sin(2*np.pi*1000*np.arange(16000)/16000)
    r=analyse_frequency(x.astype(np.float32))
    assert r["dominant_hz"]==pytest.approx(1000,abs=1)
    assert r["centroid_hz"]==pytest.approx(1000,abs=2)
    assert r["dbfs"]==pytest.approx(-9.0309,abs=.001)
    heat=np.asarray(r["spectrogram"]["db"])
    assert r["spectrogram"]["frequencies"][heat[:,10].argmax()]==1000
    assert len(r["waveform"])<=800
    assert len(r["spectrogram"]["times"])<=240

def test_silence():
    r=analyse_frequency(np.zeros(16000,dtype=np.float32))
    assert dbfs([])==-120
    assert r["dbfs"]==-120
    assert r["dominant_hz"] is None
    assert r["centroid_hz"] is None
    assert np.isfinite(r["spectrogram"]["db"]).all()

def test_alerts_consecutive_and_final_partial():
    levels=[{"t":i*.25,"fin":(i+1)*.25,"dbfs":-10 if i!=6 else -50} for i in range(20)]
    assert alerts(levels,high=-20,sustain=3)==[{"debut":1.75,"fin":5.,"seuil_dbfs":-20}]
    assert alerts(levels,high=-20,sustain=4)==[]

def test_unknown_ambiguous():
    assert decision({"A":.4})[0]=="Inconnue"
    assert decision({"A":.4})[1]
    assert decision({"A":.62}, threshold=.62)[0]=="A"
    assert decision({"A":.8,"B":.79})[0]=="Inconnue"
    assert "proches" in decision({"A":.8,"B":.79})[1]
    assert decision({"A":.9,"B":.7})[0]=="A"
    assert decision({})[0]=="Inconnue"

def test_identify_marks_only_weak_voice_matches_unknown(monkeypatch):
    from services import speakers
    monkeypatch.setattr(speakers,"embed",lambda wav:np.array([1.,0.]))
    profiles={"A":np.array([0.,1.]),"B":np.array([.1,np.sqrt(1-.1**2)])}
    result=identify(np.ones(16000),profiles,.68,.05)
    assert result["locuteur"]=="Inconnue"
    assert result["scores"]["A"] < .62

    monkeypatch.setattr(speakers,"embed",lambda wav:np.array([1.,0.]))
    profiles={"A":np.array([1.,0.]),"B":np.array([.99,np.sqrt(1-.99**2)])}
    result=identify(np.ones(16000),profiles,.68,.05)
    assert result["locuteur"]=="Inconnue"
    assert "proches" in result["raison"]

def test_mixed_voice(monkeypatch):
    from services import speakers
    vectors=iter([np.array([1.,0.]),np.array([1.,0.]),np.array([0.,1.]),np.array([0.,1.])])
    monkeypatch.setattr(speakers,"embed",lambda wav:next(vectors))
    r=identify(np.ones(48000),{"A":np.array([1.,0.]),"B":np.array([0.,1.])},.75,.05)
    # A sub-window points to another enrolled person: the segment is refused.
    assert r["locuteur"]=="Inconnue"
    assert "plusieurs voix" in r["raison"]

def test_consistency_uses_complete_windows(monkeypatch):
    from services import speakers
    lengths=[]
    def encode(wav):
        lengths.append(len(wav))
        return np.array([1.,0.])
    monkeypatch.setattr(speakers,"embed",encode)
    r=identify(np.ones(56000),{"A":np.array([1.,0.])},.75,.05)
    assert r["locuteur"]=='A'
    assert min(lengths)>=24000
    short=identify(np.ones(32000),{"A":np.array([1.,0.])},.75,.05)
    assert short["locuteur"]=='A'
    assert 'une seule mesure' in short['raison']

def test_under_one_second_is_never_named(monkeypatch):
    from services import speakers
    monkeypatch.setattr(speakers,"embed",lambda wav:np.array([0.,1.]))
    result=identify(np.ones(8000),{"A":np.array([1.,0.]),"B":np.array([0.,1.])},.75,.05)
    assert result["locuteur"]=="Inconnue" and "moins d'une seconde" in result["raison"]
    assert identify(np.ones(16000),{"A":np.array([1.,0.]),"B":np.array([0.,1.])},.75,.05)["locuteur"]=="B"

def test_enrollment_keeps_independent_voice_windows(monkeypatch):
    from services import speakers
    lengths=[]
    monkeypatch.setattr(speakers,"embed_batch",lambda clips,model=None:[(lengths.append(len(c)) or np.array([1.,0.])) for c in clips])
    samples=speakers.embed_samples(np.ones(10*16000))
    assert lengths==[48000,48000,48000]
    assert len(samples)==3

def test_multiple_profile_samples_handle_voice_variation(monkeypatch):
    from services import speakers
    monkeypatch.setattr(speakers,"embed",lambda wav:np.array([1.,0.]))
    profiles={
        "A":np.array([[1.,0.],[0.,1.]]),
        "B":np.array([[.7,np.sqrt(1-.7**2)]]),
    }
    result=identify(np.ones(32000),profiles,.75,.05)
    assert result["locuteur"]=="A"
    assert result["scores"]["A"]>result["scores"]["B"]

def test_profiles_atomic_validation(tmp_path):
    store=ProfileStore(tmp_path/"voices.json")
    profile={"echantillons":[[1.]+[0.]*255]}
    store.merge({"A":profile,"B":profile,"C":profile})
    store.merge({f"P{i}":profile for i in range(10)})  # no cap on the number of profiles
    before=store.path.read_bytes()
    with pytest.raises(ValueError):store.merge({"A":{"echantillons":[[float('nan')]*256]}})
    assert store.path.read_bytes()==before
    store.load()
    assert len(store.list())==13

def test_duration_limit():
    with pytest.raises(ValueError):read_wav(wav_bytes(np.zeros(16000*301)))

def test_configured_threshold_is_applied_exactly(monkeypatch):
    from services import speakers
    monkeypatch.setattr(speakers,"embed",lambda wav:np.array([1.,0.]))
    profile={"A":np.array([.65,np.sqrt(1-.65**2)])}
    assert identify(np.ones(16000),profile,.68,.05)["locuteur"]=="Inconnue"
    assert identify(np.ones(16000),profile,.60,.05)["locuteur"]=="A"

def test_speaker_windows_have_no_short_tail():
    from services.pipeline import speaker_windows
    windows=speaker_windows(0.,3.3,3)
    assert windows==[(0,52800)]
    windows=speaker_windows(0.,7.2,3)
    assert len(windows)==2 and min(b-a for a,b in windows)>=48000
    assert speaker_windows(1.,1.2,3)==[(16000,19200)]

def test_short_speech_is_unknown_without_model_warning(monkeypatch):
    from services import pipeline, speakers
    from schemas import AnalysisOptions
    def short(wav): raise speakers.InsufficientSpeech("court")
    monkeypatch.setattr(pipeline.speakers,"embed",short)
    monkeypatch.setattr(pipeline.vad,"speech_regions",lambda w:([(0.,1.)],"mock"))
    class Store:
        def templates(self): return {"A":np.array([[1.]+[0.]*255])}
        def list(self): return []
    r=pipeline.analyse(np.ones(32000,dtype=np.float32)*.1,Store(),AnalysisOptions(stt=False,classification=False))
    assert r["warnings"]==[]
    assert r["segments"][0]["locuteur"]=="Inconnue"
    assert "insuffisante" in r["segments"][0]["raison"]

def test_decompression_bomb_is_rejected_before_decoding():
    stream=io.BytesIO()
    sf.write(stream,np.zeros((48000*80,8),dtype=np.float32),48000,format="FLAC")
    assert len(stream.getvalue())<32*1024*1024
    with pytest.raises(ValueError,match="décodé"):read_wav(stream.getvalue())

def test_reserved_and_case_insensitive_profile_names(tmp_path):
    store=ProfileStore(tmp_path/"voices.json")
    profile={"echantillons":[[1.]+[0.]*255]}
    with pytest.raises(ValueError):store.merge({"inconnu":profile})
    store.merge({"Douaa":profile})
    store.delete("DOUAA")
    assert store.list()==[]

def test_whisper_repetition_loops_are_collapsed():
    from services.transcription import collapse_repetitions, TEMPERATURES
    assert collapse_repetitions("non non non non")=="non […]"
    looped=collapse_repetitions("Résultats de l'écran de l'écran de l'écran de l'écran")
    assert looped.count("écran")<=2 and "[…]" in looped
    assert collapse_repetitions("très très bien")=="très très bien"
    assert collapse_repetitions("un deux un deux")=="un deux un deux"
    assert len(TEMPERATURES)>1  # fallback must be possible for looping segments


def test_window_pointing_to_another_person_refuses_name(monkeypatch):
    from services import speakers
    # whole segment and 2 sub-windows look like A, one sub-window looks like B
    vectors=iter([np.array([1.,0.]),np.array([1.,0.]),np.array([1.,0.]),np.array([0.,1.])])
    monkeypatch.setattr(speakers,"embed",lambda wav:next(vectors))
    r=identify(np.ones(72000),{"A":np.array([1.,0.]),"B":np.array([0.,1.])},.6,.05)
    assert r["locuteur"]=="Inconnue" and "plusieurs voix" in r["raison"]


def test_locally_unknown_but_above_floor_is_accepted(monkeypatch):
    from services import speakers
    weak=np.array([.5,np.sqrt(1-.25)])
    vectors=iter([np.array([1.,0.]),np.array([1.,0.]),weak,weak])
    monkeypatch.setattr(speakers,"embed",lambda wav:next(vectors))
    r=identify(np.ones(72000),{"A":np.array([1.,0.]),"B":np.array([-1.,0.])},.75,.05)
    assert r["locuteur"]=="A"


def test_subwindow_below_similarity_floor_is_refused(monkeypatch):
    from services import speakers
    weak=np.array([.35,np.sqrt(1-.35**2)])
    vectors=iter([np.array([1.,0.]),np.array([1.,0.]),weak,weak])
    monkeypatch.setattr(speakers,"embed",lambda wav:next(vectors))
    r=identify(np.ones(72000),{"A":np.array([1.,0.]),"B":np.array([-1.,0.])},.75,.05)
    assert r["locuteur"]=="Inconnue" and "plancher 0.40" in r["raison"]


def _unit(i, dim=192):
    v=np.zeros(dim); v[i]=1.; return v


def test_enrollment_rejects_mixed_voices_and_lookalikes(monkeypatch):
    from services import speakers
    monkeypatch.setitem(speakers.CALIBRATION,"ecapa",{"seuil":.5,"marge":.05,"plancher":.4,"coherence":.8})
    one=[_unit(0),_unit(0),_unit(0)]
    speakers.check_enrollment(one,"A",{})
    with pytest.raises(ValueError,match="plusieurs voix"):
        speakers.check_enrollment([_unit(0),_unit(0),_unit(1),_unit(1)],"A",{})
    with pytest.raises(ValueError,match="ressemble trop"):
        speakers.check_enrollment(one,"B",{"A":np.array([_unit(0)])})
    with pytest.raises(ValueError,match="ne ressemble pas assez"):
        speakers.check_enrollment(one,"a",{"A":np.array([_unit(1)])})
    with pytest.raises(speakers.InsufficientSpeech):
        speakers.check_enrollment([_unit(0)],"A",{})


def test_profiles_ready_only_after_enough_speech_and_same_model(tmp_path, monkeypatch):
    from services import speakers
    monkeypatch.setenv("VOICESCOPE_SPEAKER_MODEL","ecapa")
    store=ProfileStore(tmp_path/"voices.json")
    store.merge({"A":{"echantillons":[_unit(0).tolist()]*2,"modele":"ecapa"},
                 "Old":{"echantillons":[[1.]+[0.]*255]*5}})
    rows={r["nom"]:r for r in store.list()}
    assert not rows["A"]["pret"] and rows["A"]["secondes_manquantes"]==6
    assert not rows["Old"]["compatible"] and not rows["Old"]["pret"]
    assert store.templates()=={}
    assert list(store.templates(include_incomplete=True))==["A"]
    store.merge({"a":{"echantillons":[_unit(0).tolist()]*2,"modele":"ecapa"}})
    assert list(store.templates())==["A"]
    with pytest.raises(ValueError,match="autre modèle"):
        store.merge({"old":{"echantillons":[_unit(0).tolist()]*2,"modele":"ecapa"}})
    with pytest.raises(ValueError):
        store.merge({"B":{"echantillons":[[1.]+[0.]*255],"modele":"ecapa"}})


def test_phrase_spanning_two_named_windows_is_unknown():
    from services.pipeline import attribute_phrase
    from schemas import AnalysisOptions
    rows=[{"debut":0.,"fin":3.,"locuteur":"A","raison":None,"scores":{"A":.9,"B":.2}},
          {"debut":3.,"fin":6.,"locuteur":"B","raison":None,"scores":{"A":.6,"B":.8}}]
    item=attribute_phrase({"debut":0.,"fin":6.},rows,AnalysisOptions(),True,.5,.05)
    assert item["locuteur"]=="Inconnue" and "plusieurs voix" in item["raison"]
    item=attribute_phrase({"debut":0.,"fin":2.5},rows,AnalysisOptions(),True,.5,.05)
    assert item["locuteur"]=="A"
