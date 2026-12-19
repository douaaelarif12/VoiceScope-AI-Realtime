import numpy as np
import pytest
from services import sound_classifier
from scripts.evaluate import edit_distance, macro_f1

def test_classifier_labels_unknown_and_timestamps(monkeypatch):
    monkeypatch.setattr(sound_classifier,"_scores",lambda wav:np.array([[.1,.9],[.2,.1]]))
    monkeypatch.setattr(sound_classifier,"_labels",["Speech","Clapping"])
    events=sound_classifier.classify(np.zeros(16000),.3)
    assert [e["categorie"] for e in events]==["Clapping","Inconnu"]
    assert events[0]["fin"]==events[1]["debut"]==.48
    assert events[-1]["fin"]==1
    assert events[0]["score"]==.9

def test_evaluation_math():
    assert edit_distance("un deux trois".split(),"un quatre trois cinq".split())==2
    assert edit_distance([],['a'])==1
    assert macro_f1([('A','A'),('B','A')])['macro']==pytest.approx(1/3)
    assert macro_f1([])['macro'] is None

def test_classifier_merges_frames_and_keeps_sounds_under_speech(monkeypatch):
    monkeypatch.setattr(sound_classifier,"_labels",["Speech","Knock","Music"])
    monkeypatch.setattr(sound_classifier,"_scores",lambda wav:np.array([
        [.9,.1,.0],[.8,.5,.0],[.85,.4,.0],[.1,.0,.05]]))
    events=sound_classifier.classify(np.zeros(32000),.3)
    speech=[e for e in events if e["categorie"]=="Speech"]
    knock=[e for e in events if e["categorie"]=="Knock"]
    assert len(speech)==1 and speech[0]["debut"]==0 and speech[0]["fin"]==pytest.approx(1.44)
    assert speech[0]["score"]==.9
    assert len(knock)==1 and knock[0]["debut"]==pytest.approx(.48) and knock[0]["fin"]==pytest.approx(1.44)
    assert events[-1]["categorie"]=="Inconnu" and events[-1]["fin"]==2

def test_yamnet_download_rejects_wrong_checksum(tmp_path,monkeypatch):
    import io as _io
    monkeypatch.delenv("YAMNET_ONNX",raising=False)
    monkeypatch.setenv("VOICESCOPE_MODELS",str(tmp_path))
    class Fake(_io.BytesIO):
        def __enter__(self):return self
        def __exit__(self,*a):return False
    monkeypatch.setattr(sound_classifier.urllib.request,"urlopen",lambda *a,**k:Fake(b"tampered"))
    with pytest.raises(RuntimeError,match="SHA-256"):sound_classifier.model_path()
    assert list(tmp_path.iterdir())==[]

def test_bundled_audioset_labels():
    labels=sound_classifier.load_labels()
    assert labels[0]=="Speech" and len(labels)==521

def test_pyav_stub_lets_faster_whisper_import(monkeypatch):
    import sys
    from services import compat
    monkeypatch.setitem(sys.modules,"av",None)
    assert compat.ensure_av_importable() is False
    assert sys.modules["av"].__voicescope_stub__
    with pytest.raises(RuntimeError):sys.modules["av"].open("x")
