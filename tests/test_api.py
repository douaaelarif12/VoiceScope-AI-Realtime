import io
import json
import numpy as np
import pytest
from fastapi.testclient import TestClient
import server
from services.speakers import ProfileStore
from services import pipeline
from test_audio import wav_bytes

@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setattr(server,"store",ProfileStore(tmp_path/"voices.json"))
    monkeypatch.setattr(server,"warm_models",lambda:None)
    server.results.clear()
    with TestClient(server.app) as c: yield c

def analyze(client,**options):
    return client.post('/api/analyse',files={'audio':('test.wav',wav_bytes(np.zeros(16000)))},data={'stt':'false','classification':'false',**options})

def test_silence_api_and_exports(client):
    r=analyze(client)
    assert r.status_code==200,r.text
    data=r.json()
    assert data['segments']==[] and data['statistics']==[]
    assert data['acoustics']['dbfs']==-120
    assert data['vad']=='silence'
    assert data['options']['seuil']==.68
    for kind,mime in [('json','application/json'),('csv','text/csv'),('txt','text/plain'),('pdf','application/pdf')]:
        export=client.get(f'/api/sessions/{data["id"]}/export/{kind}')
        assert export.status_code==200,export.text[:500]
        assert export.headers['content-type'].startswith(mime)
        if kind=='pdf': assert export.content.startswith(b'%PDF')
        if kind=='json':assert export.json()==data
    assert len(client.get('/api/sessions').json())==1
    assert client.delete(f'/api/sessions/{data["id"]}').status_code==200
    assert client.get(f'/api/sessions/{data["id"]}').status_code==404

@pytest.mark.parametrize('options',[{'fenetre':0},{'modele':'../../arbitrary'},{'langue':'xx'},{'seuil':2},{'moderate_dbfs':-10,'high_dbfs':-30},{'seuil':'NaN'}])
def test_invalid_options(client,options):
    assert analyze(client,**options).status_code==422

@pytest.mark.parametrize('raw',[b'',b'bad file',wav_bytes(np.zeros(100))])
def test_invalid_upload(client,raw):
    assert client.post('/api/analyse',files={'audio':('x.wav',raw)}).status_code==400

def test_live_transcription_darija(client,monkeypatch):
    observed={}
    monkeypatch.setattr(server,"speech_regions",lambda wav: ([(0.,1.)],"mock"))
    def fake_transcribe(wav,size,language,regions=None,live=False):
        observed.update(size=size,language=language,regions=regions,live=live)
        return ([{"debut":0.1,"fin":0.8,"texte":"بغيت نهضر بالدارجة"}],"darija")
    monkeypatch.setattr(server.transcription,"transcribe",fake_transcribe)
    response=client.post(
        '/api/transcription-live',
        files={'audio':('live.wav',wav_bytes(np.ones(16000)*.1))},
        data={'modele':'tiny','langue':'darija','offset':'5'},
    )
    assert response.status_code==200,response.text
    assert observed=={'size':'tiny','language':'darija','regions':[(0.,1.)],'live':True}
    assert response.json()=={
        'langue':'darija',
        'speaker':{'locuteur':'Inconnue','raison':'aucun profil','scores':None},
        'segments':[{
            'debut':5.1,'fin':5.8,'texte':'بغيت نهضر بالدارجة',
            'locuteur':'Inconnue','raison':'aucun profil','scores':None,
        }],
    }

def test_live_transcription_returns_registered_speaker(client,monkeypatch):
    observed={}
    monkeypatch.setattr(server,"speech_regions",lambda wav: ([(0.,1.)],"mock"))
    monkeypatch.setattr(server.store,"templates",lambda: {"Douaa":np.ones((1,256))})
    def fake_identify(wav,profiles,threshold,margin,threshold_tolerance):
        observed.update(
            profiles=list(profiles),threshold=threshold,margin=margin,
            threshold_tolerance=threshold_tolerance,
        )
        return {"locuteur":"Douaa","raison":None,"scores":{"Douaa":.83}}
    monkeypatch.setattr(server,"identify",fake_identify)
    monkeypatch.setattr(
        server.transcription,"transcribe",
        lambda *args,**kwargs: ([{"debut":0.,"fin":1.,"texte":"Bonjour"}],"fr"),
    )
    response=client.post(
        '/api/transcription-live',
        files={'audio':('live.wav',wav_bytes(np.ones(16000)*.1))},
        data={'seuil':'.72','ecart':'.06'},
    )
    assert response.status_code==200,response.text
    assert observed=={
        'profiles':['Douaa'],'threshold':.72,'margin':.06,'threshold_tolerance':0,
    }
    data=response.json()
    assert data['speaker']['locuteur']=='Douaa'
    assert data['segments'][0]['locuteur']=='Douaa'
    assert data['segments'][0]['scores']=={'Douaa':pytest.approx(.83)}

def test_security_and_schema(client):
    assert client.get('/api/etat',headers={'origin':'https://evil.example'}).status_code==403
    assert client.get('/api/etat',headers={'host':'evil.example'}).status_code==400
    assert client.post('/api/analyse',headers={'content-length':str(40*1024*1024)}).status_code==413
    schema=client.get('/openapi.json').json()
    assert 'AnalysisResult' in schema['components']['schemas']

def test_etat_runs_each_model_probe(client,monkeypatch):
    observed=[]
    monkeypatch.setattr(server,"speech_regions",lambda wav:(observed.append("vad") or [],"silero"))
    monkeypatch.setattr(server,"_speaker_probe",lambda wav:(observed.append("speaker") or np.ones(256)))
    def fake_transcribe(wav,size,language,**options):
        observed.append(f"whisper_{size}")
        return [],language
    monkeypatch.setattr(server.transcription,"transcribe",fake_transcribe)
    monkeypatch.setattr(
        server.sound_classifier,"classify",
        lambda wav:(observed.append("yamnet") or []),
    )

    response=client.get('/api/etat')

    assert response.status_code==200
    assert set(observed)=={
        "vad","speaker","whisper_tiny","whisper_base","whisper_small","yamnet",
    }
    data=response.json()
    assert data["ready"] is True
    assert all(model["ok"] for model in data["models"].values())

def test_etat_reports_model_inference_failure(client,monkeypatch):
    monkeypatch.setattr(server,"speech_regions",lambda wav:([], "silero"))
    monkeypatch.setattr(server,"_speaker_probe",lambda wav:np.ones(256))
    def fake_transcribe(wav,size,language,**options):
        if size=="small":
            raise OSError("weights unavailable")
        return [],language
    monkeypatch.setattr(server.transcription,"transcribe",fake_transcribe)
    monkeypatch.setattr(server.sound_classifier,"classify",lambda wav:[])

    response=client.get('/api/etat')

    assert response.status_code==200
    data=response.json()
    assert data["ready"] is False
    assert data["stt_disponible"] is False
    assert data["models"]["whisper_small"]["ok"] is False
    assert data["models"]["whisper_small"]["error"]=="OSError: weights unavailable"

def test_vad_falls_back_after_unexpected_model_error(monkeypatch):
    from services import vad

    def broken_silero(*args,**kwargs):
        raise RuntimeError("native runtime failure")
    monkeypatch.setattr(vad,"_silero_regions",broken_silero,raising=False)
    monkeypatch.setattr(vad,"_webrtc_regions",lambda wav:([(0.,1.)],"webrtc"))
    monkeypatch.setattr(vad,"dbfs",lambda wav:-20)
    result=vad.speech_regions(np.ones(16000,dtype=np.float32))
    assert result==([(0.,1.)],"webrtc")

def test_host_and_origin_allowlists_can_be_configured(monkeypatch):
    monkeypatch.setenv('VOICESCOPE_ALLOWED_HOSTS','demo.example,127.0.0.1')
    monkeypatch.setenv('VOICESCOPE_ALLOWED_ORIGINS','https://demo.example')
    assert server.setting_list('VOICESCOPE_ALLOWED_HOSTS',[])==['demo.example','127.0.0.1']
    assert server.setting_list('VOICESCOPE_ALLOWED_ORIGINS',[])==['https://demo.example']

def test_profiles_import_delete(client):
    profile={'A':{'echantillons':[[1.]+[0.]*255]}}
    r=client.post('/api/voix/import',files={'fichier':('voices.json',json.dumps(profile))})
    assert r.status_code==200
    assert client.get('/api/voix/export').json()['A']['echantillons']==profile['A']['echantillons']
    assert client.delete('/api/personnes/A').status_code==200
    assert client.delete('/api/personnes/A').status_code==404

def test_pipeline_mixed_transcript_and_statistics(client,monkeypatch):
    monkeypatch.setattr(pipeline.vad,'speech_regions',lambda w:([(0.,2.),(2.,4.)],'mock'))
    monkeypatch.setattr(pipeline.transcription,'transcribe',lambda *a,**k:([{'debut':0.,'fin':4.,'texte':'Bonjour à tous'}],'fr'))
    names=iter(['A','B'])
    monkeypatch.setattr(pipeline.speakers,'identify',lambda *a:{'locuteur':next(names),'raison':None,'scores':{'A':.8,'B':.5}})
    r=client.post('/api/analyse',files={'audio':('x.wav',wav_bytes(np.ones(64000)*.1))},data={'classification':'false'})
    assert r.status_code==200,r.text
    data=r.json()
    assert data['transcriptions'][0]['locuteur']=='A'
    assert data['transcriptions'][0]['scores']=={'A':pytest.approx(.8),'B':pytest.approx(.5)}
    assert sum(s['secondes'] for s in data['statistics'])==4
    assert sum(s['participation'] for s in data['statistics'])==100

def test_weak_transcript_match_is_unknown_but_close_good_match_is_named(client,monkeypatch):
    monkeypatch.setattr(pipeline.vad,'speech_regions',lambda w:([(0.,1.),(1.,2.)],'mock'))
    monkeypatch.setattr(
        pipeline.transcription,'transcribe',
        lambda *a,**k:([{'debut':0.,'fin':1.,'texte':'Voix faible'},
                        {'debut':1.,'fin':2.,'texte':'Voix proche'}],'fr'),
    )
    results=iter([
        {'locuteur':'Inconnu','raison':'similarité insuffisante','scores':{'A':.4,'B':.3}},
        {'locuteur':'A','raison':'scores proches : personne au score le plus élevé retenue','scores':{'A':.8,'B':.79}},
    ])
    monkeypatch.setattr(pipeline.speakers,'identify',lambda *a:next(results))
    response=client.post(
        '/api/analyse',
        files={'audio':('x.wav',wav_bytes(np.ones(32000)*.1))},
        data={'classification':'false'},
    )
    assert response.status_code==200,response.text
    transcript=response.json()['transcriptions']
    assert [item['locuteur'] for item in transcript]==['Inconnu','A']

def test_missing_models_degrade_explicitly(client,monkeypatch):
    def fail(*a):raise ImportError('missing')
    monkeypatch.setattr(pipeline.vad,'speech_regions',fail)
    monkeypatch.setattr(pipeline.transcription,'transcribe',fail)
    monkeypatch.setattr(pipeline.sound_classifier,'classify',fail)
    r=client.post('/api/analyse',files={'audio':('x.wav',wav_bytes(np.ones(16000)*.1))})
    assert r.status_code==200
    assert len(r.json()['warnings'])==3
    assert r.json()['segments']==[]

def test_csv_injection():
    from services.reports import csv_safe
    assert csv_safe('=HYPERLINK("evil")').startswith("'")
    assert csv_safe('  +formula').startswith("'")

def test_history_bounded(client):
    ids=[analyze(client).json()['id'] for _ in range(11)]
    assert len(client.get('/api/sessions').json())==10
    assert client.get('/api/sessions/'+ids[0]).status_code==404
    server.results.clear()
    server.load_results()
    assert len(client.get('/api/sessions').json())==10
    assert client.get('/api/sessions/'+ids[0]).status_code==404

def test_history_persists_after_reload_and_delete(client):
    session=analyze(client).json()
    session_id=session['id']

    server.results.clear()
    server.load_results()
    assert client.get('/api/sessions/'+session_id).json()==session

    assert client.delete('/api/sessions/'+session_id).status_code==200
    server.results.clear()
    server.load_results()
    assert client.get('/api/sessions/'+session_id).status_code==404

def test_enrollment_rejects_non_speech(client,monkeypatch):
    monkeypatch.setattr(server,'speech_regions',lambda wav:([],'silero'))
    r=client.post('/api/personnes',data={'nom':'A'},files={'audio':('noise.wav',wav_bytes(np.ones(64000)*.1))})
    assert r.status_code==400
    assert client.get('/api/personnes').json()==[]

def test_enrollment_stores_multiple_voice_templates(client,monkeypatch):
    monkeypatch.setattr(server,'speech_regions',lambda wav:([(0.,10.)],'silero'))
    monkeypatch.setattr(server,'embed_samples',lambda wav:[np.eye(1,256,0)[0],np.eye(1,256,1)[0],np.eye(1,256,2)[0]])
    response=client.post('/api/personnes',data={'nom':'A'},files={'audio':('voice.wav',wav_bytes(np.ones(10*16000)*.1))})
    assert response.status_code==200,response.text
    assert response.json()['personnes'][0]['echantillons']==3
    assert len(server.store.voices['A']['echantillons'])==3
