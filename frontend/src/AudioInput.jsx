import { useEffect, useMemo, useRef, useState } from "react";
import {
  dominantFrequency,
  samplesToWav16k,
  toWav16k,
  waveformBars,
} from "./audio.js";

export default function AudioInput({
  value,
  onChange,
  compact = false,
  onLiveChunk,
  onRecordingStart,
}) {
  const [enCours, setEnCours] = useState(false);
  const [secondes, setSecondes] = useState(0);
  const [niveau, setNiveau] = useState(0);
  const [niveauDbfs, setNiveauDbfs] = useState(-120);
  const [frequenceHz, setFrequenceHz] = useState(null);
  const [paroleDetectee, setParoleDetectee] = useState(false);
  const [mesureDisponible, setMesureDisponible] = useState(false);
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
    clearInterval(s.liveTimer);
    clearTimeout(s.limit);
    if (s.processor) {
      s.processor.onaudioprocess = null;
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
    setMesureDisponible(false);
  }

  function dessinerOnde(samples, active) {
    const canvas = onde.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    const width = Math.round(rect.width);
    const height = Math.round(rect.height);
    if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
    }
    const context = canvas.getContext("2d");
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.clearRect(0, 0, width, height);

    const bars = waveformBars(samples, 88);
    const previous = r.current.waveformLevels?.length === bars.length
      ? r.current.waveformLevels
      : new Float32Array(bars.length);
    r.current.waveformLevels = previous;
    const gap = 2;
    const barWidth = Math.max(1.5, width / bars.length - gap);
    const center = height / 2;
    const maxHeight = height * 0.44;
    const gradient = context.createLinearGradient(0, 0, width, 0);
    gradient.addColorStop(0, "#ffb21c");
    gradient.addColorStop(0.28, "#ff3f9f");
    gradient.addColorStop(0.58, "#aa67ff");
    gradient.addColorStop(1, "#1be7ff");
    context.fillStyle = gradient;
    context.shadowBlur = active ? 12 : 0;
    context.shadowColor = "#b45cff";

    for (let index = 0; index < bars.length; index++) {
      const target = active ? Math.min(1, bars[index] * 9) : 0;
      previous[index] = previous[index] * (active ? 0.68 : 0.82) + target * (active ? 0.32 : 0.18);
      const amplitude = Math.max(active ? 2 : 0.6, previous[index] * maxHeight);
      const x = index * (barWidth + gap);
      context.fillRect(x, center - amplitude, barWidth, amplitude * 2);
    }
  }

  function envoyerSegmentDirect(force = false) {
    const s = r.current;
    if (!onLiveChunk || !s.ac || !s.chunks) return;
    const debut = s.liveIndex || 0;
    const fin = s.chunks.length;
    if (fin <= debut) return;
    const morceaux = s.chunks.slice(debut, fin);
    const taille = morceaux.reduce((total, chunk) => total + chunk.length, 0);
    const duree = taille / s.ac.sampleRate;
    if (duree < (force ? 0.8 : 3)) return;

    const echantillons = new Float32Array(taille);
    let position = 0;
    for (const morceau of morceaux) {
      echantillons.set(morceau, position);
      position += morceau.length;
    }
    const offset = s.liveOffset || 0;
    s.liveIndex = fin;
    s.liveOffset = offset + duree;
    s.liveQueue = (s.liveQueue || Promise.resolve())
      .then(async () => {
        const wav = await samplesToWav16k(echantillons, s.ac.sampleRate);
        await onLiveChunk(wav, { offset, duree });
      })
      .catch((e) =>
        setErreur("Transcription directe indisponible : " + e.message),
      );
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
      const processor = ac.createScriptProcessor(4096, 1, 1);
      const an = ac.createAnalyser();
      an.fftSize = 2048;
      an.smoothingTimeConstant = 0.75;
      const source = ac.createMediaStreamSource(stream);
      source.connect(an);
      source.connect(processor);
      const silence = ac.createGain();
      silence.gain.value = 0;
      processor.connect(silence);
      silence.connect(ac.destination);
      processor.onaudioprocess = (event) => {
        chunks.push(new Float32Array(event.inputBuffer.getChannelData(0)));
      };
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

        dessinerOnde(buf, detection.active);

        setNiveau(Math.min(rms * 8, 1));
        setNiveauDbfs(Math.max(-120, dbfs));
        setMesureDisponible(true);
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
        liveIndex: 0,
        liveOffset: 0,
        liveQueue: Promise.resolve(),
        timer: setInterval(() => setSecondes((s) => s + 1), 1000),
        liveTimer: onLiveChunk
          ? setInterval(() => envoyerSegmentDirect(false), 5000)
          : null,
        limit: setTimeout(arreter, 299000),
      };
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
    envoyerSegmentDirect(true);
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
      {(enCours || mesureDisponible) && (
        <div className="live-voice">
          <div className={`live-waveform ${enCours && paroleDetectee ? "speaking" : "listening"}`}>
            <canvas
              ref={onde}
              role="img"
              aria-label={enCours ? "Onde audio du microphone en temps réel" : "Dernière onde capturée au microphone"}
            />
            <span>
              {enCours
                ? paroleDetectee ? "Onde vocale en direct" : "En attente de voix…"
                : "Dernière onde capturée"}
            </span>
          </div>
          <div
            className={`live-voice-status ${enCours && paroleDetectee ? "speaking" : "listening"}`}
            role="status"
            aria-live="polite"
          >
            <span className="live-voice-dot" aria-hidden="true" />
            <span className="live-voice-copy">
              <strong>
                {enCours ? paroleDetectee ? "Voix détectée" : "En écoute…" : "Mesure conservée"}
              </strong>
              <small>
                {enCours
                  ? paroleDetectee
                    ? "Activité vocale probable en temps réel"
                    : "Parlez près du microphone"
                  : "Dernière mesure du microphone"}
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
          <audio controls src={url} />
          <button type="button" className="link" onClick={() => onChange(null)}>
            Effacer
          </button>
        </div>
      )}
    </div>
  );
}
