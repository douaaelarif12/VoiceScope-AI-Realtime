import { useEffect, useMemo, useRef, useState } from "react";
import {
  dominantFrequency,
  livePhrase,
  samplesToWav16k,
  toWav16k,
} from "./audio.js";
import { drawWave } from "./wave.js";
import WavePlayer from "./WavePlayer.jsx";

const BARS = 200; // about 3.3 seconds on screen at 60 images per second

// Capture thread: collects 128-sample render quanta into 4096-sample blocks.
// Replaces the deprecated ScriptProcessorNode when AudioWorklet is available.
const WORKLET_SOURCE = `
class VoiceScopeCapture extends AudioWorkletProcessor {
  constructor() { super(); this.buffer = new Float32Array(4096); this.size = 0; }
  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (channel) {
      let offset = 0;
      while (offset < channel.length) {
        const count = Math.min(channel.length - offset, this.buffer.length - this.size);
        this.buffer.set(channel.subarray(offset, offset + count), this.size);
        this.size += count;
        offset += count;
        if (this.size === this.buffer.length) {
          this.port.postMessage(this.buffer, [this.buffer.buffer]);
          this.buffer = new Float32Array(4096);
          this.size = 0;
        }
      }
    }
    return true;
  }
}
registerProcessor("voicescope-capture", VoiceScopeCapture);
`;

async function createCaptureNode(ac, source, sink, onChunk) {
  if (ac.audioWorklet && window.AudioWorkletNode) {
    const url = URL.createObjectURL(
      new Blob([WORKLET_SOURCE], { type: "application/javascript" }),
    );
    try {
      await ac.audioWorklet.addModule(url);
      const node = new AudioWorkletNode(ac, "voicescope-capture", {
        numberOfInputs: 1,
        numberOfOutputs: 1,
        channelCount: 1,
      });
      node.port.onmessage = (event) => onChunk(event.data);
      source.connect(node);
      node.connect(sink);
      return node;
    } catch {
      // Fall back to ScriptProcessorNode below.
    } finally {
      URL.revokeObjectURL(url);
    }
  }
  const processor = ac.createScriptProcessor(4096, 1, 1);
  processor.onaudioprocess = (event) =>
    onChunk(new Float32Array(event.inputBuffer.getChannelData(0)));
  source.connect(processor);
  processor.connect(sink);
  return processor;
}

export default function AudioInput({
  value,
  onChange,
  compact = false,
  onLiveChunk,
  onRecordingStart,
  liveSession,
}) {
  const [enCours, setEnCours] = useState(false);
  const [secondes, setSecondes] = useState(0);
  const [niveau, setNiveau] = useState(0);
  const [niveauDbfs, setNiveauDbfs] = useState(-120);
  const [frequenceHz, setFrequenceHz] = useState(null);
  const [paroleDetectee, setParoleDetectee] = useState(false);
  const [erreur, setErreur] = useState("");
  const [occupe, setOccupe] = useState(false);
  const r = useRef({});
  const fichier = useRef(null);
  const onde = useRef(null);

  const url = useMemo(
    () => (value ? URL.createObjectURL(value) : null),
    [value],
  );
  useEffect(() => () => url && URL.revokeObjectURL(url), [url]);
  useEffect(
    () => () => {
      arreterTout();
    },
    [],
  );

  function arreterTout() {
    const s = r.current;
    cancelAnimationFrame(s.raf);
    clearInterval(s.timer);
    s.arret = true;
    clearTimeout(s.limit);
    if (s.processor) {
      s.processor.onaudioprocess = null;
      if (s.processor.port) s.processor.port.onmessage = null;
      s.processor.disconnect();
    }
    s.ac && s.ac.state !== "closed" && s.ac.close();
    s.stream && s.stream.getTracks().forEach((t) => t.stop());
  }

  function reinitialiserDetection() {
    setNiveau(0);
    setNiveauDbfs(-120);
    setFrequenceHz(null);
    setParoleDetectee(false);
    r.current.historique = null;
  }

  // Live: one bar per screen image, newest on the right. Scaled to the
  // loudest recent bar (with a floor, so background noise stays small).
  function dessinerOnde(samples, sampleRate) {
    const s = r.current;
    if (!s.historique) {
      s.historique = new Float32Array(BARS);
      s.trame = 0;
    }
    // Only the newest 17 ms: each bar shows a new piece of sound.
    const recent = samples.subarray(Math.max(0, samples.length - Math.round(sampleRate / 60)));
    let pic = 0;
    for (const v of recent) pic = Math.max(pic, Math.abs(v));
    s.historique.copyWithin(0, 1);
    s.historique[BARS - 1] = pic;
    s.trame += 1;
    // Two new bars per drawing: same speed on screen, half the work.
    if (s.trame % 2) return;
    drawWave(onde.current, s.historique, {
      scale: Math.max(0.03, ...s.historique),
      first: s.trame,
    });
  }

  function extraire(s, debut, fin) {
    const morceaux = s.chunks.slice(debut, fin);
    const samples = new Float32Array(morceaux.reduce((n, m) => n + m.length, 0));
    let position = 0;
    for (const morceau of morceaux) {
      samples.set(morceau, position);
      position += morceau.length;
    }
    return samples;
  }

  // One request at a time. While a phrase is being spoken its text is sent
  // again as a draft; after a short pause it is sent once more as final.
  async function suivreDirect(s) {
    const rate = s.ac.sampleRate;
    let debut = 0;
    let offset = 0;
    let dernierBrouillon = 0;
    while (true) {
      const arret = s.arret;
      const fin = s.chunks.length;
      const phrase = livePhrase(s.chunks, debut, fin, rate);
      try {
        if (phrase.cut !== null || arret) {
          const coupe = phrase.cut ?? fin;
          const samples = extraire(s, debut, coupe);
          const duree = samples.length / rate;
          const position = offset;
          const retard = s.chunks.slice(coupe).reduce((n, m) => n + m.length, 0) / rate;
          debut = coupe;
          offset += duree;
          dernierBrouillon = 0;
          if (phrase.spoken && duree >= 0.6) {
            await onLiveChunk(await samplesToWav16k(samples, rate), {
              offset: position,
              provisoire: false,
              // Behind the speaker (slow or busy PC): use the fast model to catch up.
              rapide: retard > 2.5,
            });
          }
          if (arret && debut >= s.chunks.length) return;
          continue;
        }
        if (phrase.spoken && phrase.seconds >= 0.8 && phrase.seconds - dernierBrouillon >= 0.4) {
          dernierBrouillon = phrase.seconds;
          await onLiveChunk(await samplesToWav16k(extraire(s, debut, fin), rate), { offset, provisoire: true });
          continue;
        }
      } catch (e) {
        setErreur("Transcription directe indisponible : " + e.message);
        if (arret && debut >= s.chunks.length) return;
      }
      await new Promise((resolve) => setTimeout(resolve, 100));
    }
  }

  async function demarrer() {
    setErreur("");
    if (!navigator.mediaDevices?.getUserMedia) {
      setErreur(
        "Micro indisponible : ouvrez l'application via http://localhost:8000.",
      );
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: false,
          noiseSuppression: false,
          autoGainControl: false,
        },
      });
      r.current.stream = stream;
      const ac = new (window.AudioContext || window.webkitAudioContext)();
      r.current.ac = ac;
      await ac.resume();
      const chunks = [];
      const an = ac.createAnalyser();
      an.fftSize = 2048;
      an.smoothingTimeConstant = 0.75;
      const source = ac.createMediaStreamSource(stream);
      source.connect(an);
      const silence = ac.createGain();
      silence.gain.value = 0;
      silence.connect(ac.destination);
      const processor = await createCaptureNode(ac, source, silence, (chunk) =>
        chunks.push(chunk),
      );
      r.current.processor = processor;
      const buf = new Float32Array(an.fftSize);
      const spectre = new Float32Array(an.frequencyBinCount);
      const detection = {
        bruit: 0.008,
        tramesActives: 0,
        tramesSilencieuses: 0,
        active: false,
        frequence: null,
      };
      const tick = () => {
        an.getFloatTimeDomainData(buf);
        let sommeCarres = 0;
        for (const v of buf) sommeCarres += v * v;
        const rms = Math.sqrt(sommeCarres / buf.length);
        const dbfs = rms > 1e-6 ? 20 * Math.log10(rms) : -120;

        // Estimation locale et adaptative : elle indique une activité vocale
        // probable sans prétendre identifier le locuteur en temps réel.
        if (!detection.active && rms < 0.08) {
          detection.bruit = detection.bruit * 0.97 + rms * 0.03;
        }
        const seuilActivation = Math.max(0.018, detection.bruit * 3.2);
        const seuilRelachement = Math.max(0.012, detection.bruit * 2);

        if (rms >= seuilActivation) {
          detection.tramesActives += 1;
          detection.tramesSilencieuses = 0;
        } else if (rms < seuilRelachement) {
          detection.tramesSilencieuses += 1;
          detection.tramesActives = 0;
        }

        if (!detection.active && detection.tramesActives >= 3) {
          detection.active = true;
          setParoleDetectee(true);
        } else if (detection.active && detection.tramesSilencieuses >= 12) {
          detection.active = false;
          setParoleDetectee(false);
        }

        if (detection.active && rms >= seuilRelachement) {
          an.getFloatFrequencyData(spectre);
          const frequence = dominantFrequency(
            spectre,
            ac.sampleRate,
            an.fftSize,
          );
          if (frequence != null) {
            detection.frequence = detection.frequence == null
              ? frequence
              : detection.frequence * 0.72 + frequence * 0.28;
            setFrequenceHz(detection.frequence);
          }
        } else if (!detection.active) {
          detection.frequence = null;
          setFrequenceHz(null);
        }

        dessinerOnde(buf, ac.sampleRate);

        // The figures change about 10 times per second, enough to read them.
        if (r.current.trame % 6 === 0) {
          setNiveau(Math.min(rms * 8, 1));
          setNiveauDbfs(Math.max(-120, dbfs));
        }
        r.current.raf = requestAnimationFrame(tick);
      };
      reinitialiserDetection();
      onRecordingStart?.();
      tick();
      setSecondes(0);
      r.current = {
        ...r.current,
        stream,
        ac,
        processor,
        chunks,
        arret: false,
        timer: setInterval(() => setSecondes((s) => s + 1), 1000),
        limit: setTimeout(arreter, 299000),
      };
      if (onLiveChunk) {
        const direct = suivreDirect(r.current);
        // Lets the final analysis wait for the last live phrase.
        if (liveSession) liveSession.current = direct;
      }
      setEnCours(true);
      onChange(null);
    } catch (e) {
      arreterTout();
      setErreur(
        e.name === "NotAllowedError"
          ? "Accès au micro refusé : cliquez sur le cadenas à côté de l'adresse puis autorisez le micro."
          : "Micro introuvable : " + e.message,
      );
    }
  }

  function arreter() {
    setEnCours(false);
    const { ac, chunks = [] } = r.current;
    if (!ac) return;
    const sampleRate = ac.sampleRate;
    const length = chunks.reduce((total, chunk) => total + chunk.length, 0);
    const samples = new Float32Array(length);
    let offset = 0;
    for (const chunk of chunks) {
      samples.set(chunk, offset);
      offset += chunk.length;
    }
    arreterTout();
    setOccupe(true);
    samplesToWav16k(samples, sampleRate)
      .then(onChange)
      .catch((e) => setErreur("Impossible de lire l'enregistrement : " + e.message))
      .finally(() => {
        setOccupe(false);
        r.current = {};
      });
  }

  async function choisir(e) {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    setErreur("");
    setOccupe(true);
    try {
      onChange(await toWav16k(f));
    } catch (err) {
      setErreur("Fichier audio non pris en charge : " + err.message);
    } finally {
      setOccupe(false);
    }
  }

  const mm = String(Math.floor(secondes / 60)).padStart(2, "0");
  const ss = String(secondes % 60).padStart(2, "0");

  return (
    <div className={"audio-input" + (compact ? " compact" : "")}>
      <div className="audio-actions">
        {!enCours ? (
          <button
            type="button"
            className="btn rec"
            onClick={demarrer}
            disabled={occupe}
          >
            <span className="dot" /> Enregistrer
          </button>
        ) : (
          <button type="button" className="btn stop" onClick={arreter}>
            ■ Arrêter · {mm}:{ss}
          </button>
        )}
        <button
          type="button"
          className="btn ghost"
          onClick={() => fichier.current.click()}
          disabled={enCours || occupe}
        >
          Importer un fichier
        </button>
        <input
          ref={fichier}
          type="file"
          accept="audio/*,.wav,.mp3,.m4a,.ogg,.webm"
          hidden
          onChange={choisir}
        />
      </div>
      {enCours && (
        <div className="live-voice">
          <div className={`live-waveform ${paroleDetectee ? "speaking" : "listening"}`}>
            <canvas
              ref={onde}
              role="img"
              aria-label="Onde audio du microphone en temps réel"
            />
            <span>
              {paroleDetectee ? "Onde vocale en direct" : "En attente de voix…"}
            </span>
          </div>
          <div
            className={`live-voice-status ${paroleDetectee ? "speaking" : "listening"}`}
            role="status"
            aria-live="polite"
          >
            <span className="live-voice-dot" aria-hidden="true" />
            <span className="live-voice-copy">
              <strong>
                {paroleDetectee ? "Voix détectée" : "En écoute…"}
              </strong>
              <small>
                {paroleDetectee
                  ? "Activité vocale probable en temps réel"
                  : "Parlez près du microphone"}
              </small>
            </span>
            <span className="live-voice-metrics">
              <span>
                {niveauDbfs <= -119 ? "Silence" : `${niveauDbfs.toFixed(0)} dBFS`}
              </span>
              <span>
                {frequenceHz == null
                  ? "— Hz"
                  : `${Math.round(frequenceHz)} Hz`}
              </span>
            </span>
          </div>
          <div
            className={`meter ${paroleDetectee ? "speaking" : ""}`}
            role="meter"
            aria-label="Niveau du microphone"
            aria-valuemin="0"
            aria-valuemax="100"
            aria-valuenow={Math.round(niveau * 100)}
          >
            <div style={{ width: `${niveau * 100}%` }} />
          </div>
        </div>
      )}
      {occupe && <div className="hint">Conversion de l'audio…</div>}
      {erreur && <div className="alert err">{erreur}</div>}
      {url && !enCours && (
        <div className="preview">
          <WavePlayer blob={value} url={url} />
          <button type="button" className="link" onClick={() => onChange(null)}>
            Effacer
          </button>
        </div>
      )}
    </div>
  );
}
