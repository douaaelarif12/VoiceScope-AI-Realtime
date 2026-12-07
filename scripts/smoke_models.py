"""Run installed models on WAV files in tmp/audio; fail if any stage fails."""
import json
import os
import sys
import time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
local_app_data=os.getenv("LOCALAPPDATA") or str(Path.home()/"AppData"/"Local")
os.environ["TFHUB_CACHE_DIR"]=str(Path(local_app_data)/"VoiceScope"/"tfhub-cache")
from services.acoustics import read_wav
from services import speakers, transcription, vad, sound_classifier

out=[]
failed=False
for file in Path("tmp/audio").glob("*.wav"):
    wav=read_wav(file.read_bytes())
    calls=[("silero",lambda:vad.speech_regions(wav)),
           ("resemblyzer",lambda:{"embedding_dim":len(speakers.embed(wav))}),
           ("whisper_tiny",lambda:transcription.transcribe(wav,"tiny","en")),
           ("whisper_base",lambda:transcription.transcribe(wav,"base","en")),
           ("whisper_small",lambda:transcription.transcribe(wav,"small","en")),
           ("yamnet",lambda:sound_classifier.classify(wav))]
    for name,call in calls:
        start=time.perf_counter()
        try:
            value=call()
            row={"file":file.name,"model":name,"ok":True,"result":value}
        except Exception as exc:
            failed=True
            row={"file":file.name,"model":name,"ok":False,"error":str(exc)}
        if name=="silero" and row["ok"] and value[1]!="silero":
            failed=True
            row={"file":file.name,"model":name,"ok":False,
                 "error":f"Silero unavailable; {value[1]} fallback used"}
        row["seconds"]=time.perf_counter()-start
        out.append(row)
        if row["ok"]:
            if name=="silero":
                result={"method":value[1],"regions":len(value[0])}
            elif name=="resemblyzer":
                result=value
            elif name.startswith("whisper_"):
                result={"segments":len(value[0]),"language":value[1]}
            else:
                result={"events":len(value),"categories":sorted({e["categorie"] for e in value})}
            summary={"file":file.name,"model":name,"ok":True,"result":result,"seconds":row["seconds"]}
        else:
            summary=row
        print(json.dumps(summary,ensure_ascii=True),flush=True)
Path("tmp/model-smoke.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
if not out or failed:
    raise SystemExit(1)
