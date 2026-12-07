import { useEffect, useRef, useState, lazy, Suspense } from "react";
import {
  Activity,
  LayoutDashboard,
  Users,
  AudioLines,
  MessageSquare,
  ChartNoAxesCombined,
  FileDown,
  Settings,
  CalendarDays,
  Play,
  Trash2,
  ShieldCheck,
  ArrowUpRight,
} from "lucide-react";
import AudioInput from "./AudioInput.jsx";
import { api } from "./api.js";

const visual = (name) => {
  const View = lazy(() =>
    import("./visuals.jsx").then((module) => ({ default: module[name] })),
  );
  return (props) => (
    <Suspense fallback={<p role="status">Chargement du graphique…</p>}>
      <View {...props} />
    </Suspense>
  );
};
const SignalChart = visual("SignalChart"),
  Spectrogram = visual("Spectrogram"),
  Participation = visual("Participation"),
  Categories = visual("Categories");

const navigation = [
  ["Overview", LayoutDashboard],
  ["Voice Profiles", Users],
  ["Audio Analysis", AudioLines],
  ["Transcription", MessageSquare],
  ["Analytics", ChartNoAxesCombined],
  ["Reports", FileDown],
  ["Schedule", CalendarDays],
  ["Settings", Settings],
];
const defaults = {
  stt: true,
  modele: "base",
  langue: "fr",
  fenetre: 3,
  seuil: 0.68,
  ecart: 0.05,
  classification: true,
  sound_threshold: 0.3,
  moderate_dbfs: -35,
  high_dbfs: -20,
  alert_seconds: 3,
};
const clock = (v) =>
  `${String(Math.floor(v / 60)).padStart(2, "0")}:${(v % 60).toFixed(1).padStart(4, "0")}`;
const number = (v, unit = "", digits = 1) =>
  v == null ? "—" : `${v.toFixed(digits)}${unit}`;
const colors = ["#818cf8", "#22d3ee", "#34d399"];

export default function App() {
  const [page, setPage] = useState("Overview"),
    [status, setStatus] = useState(null),
    [people, setPeople] = useState([]);
  const [name, setName] = useState(""),
    [voice, setVoice] = useState(null),
    [audio, setAudio] = useState(null),
    [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false),
    [notice, setNotice] = useState(null),
    [history, setHistory] = useState([]),
    [selected, setSelected] = useState(0);
  const activeRuns = useRef(0);
  const [liveTranscript, setLiveTranscript] = useState([]),
    [liveLanguage, setLiveLanguage] = useState(null),
    [liveSpeaker, setLiveSpeaker] = useState("En attente"),
    [liveBusy, setLiveBusy] = useState(false);
  const [schedule, setSchedule] = useState(() => {
    try { return JSON.parse(localStorage.getItem("voicescope-schedule") || "[]"); }
    catch { return []; }
  });
  const [selectedSchedule, setSelectedSchedule] = useState("");
  const [scheduleDraft, setScheduleDraft] = useState({
    professeur: "", classe: "", matiere: "", salle: "", semestre: "Semestre 1", semaine: "Toutes", jour: "Lundi", debut: "08:00", fin: "09:00",
  });
  const [options, setOptions] = useState(() => {
    try {
      return {
        ...defaults,
        ...JSON.parse(localStorage.getItem("voicescope-settings") || "{}"),
      };
    } catch {
      return defaults;
    }
  });
  const refresh = async () => {
    try {
      const [s, p, h] = await Promise.all([
        api.etat(),
        api.personnes(),
        api.sessions(),
      ]);
      setStatus(s);
      setPeople(p);
      setHistory(h);
    } catch (e) {
      setStatus(null);
      setNotice({ error: true, text: e.message });
    }
  };
  useEffect(() => {
    refresh();
  }, []);
  useEffect(() => {
    localStorage.setItem("voicescope-settings", JSON.stringify(options));
  }, [options]);
  useEffect(() => {
    localStorage.setItem("voicescope-schedule", JSON.stringify(schedule));
  }, [schedule]);
  const run = async (action) => {
    activeRuns.current += 1;
    setBusy(true);
    setNotice(null);
    try {
      await action();
    } catch (e) {
      setNotice({ error: true, text: e.message });
    } finally {
      activeRuns.current = Math.max(0, activeRuns.current - 1);
      setBusy(activeRuns.current > 0);
    }
  };
  const analyse = () =>
    run(async () => {
      const context = schedule.find((s) => s.id === selectedSchedule);
      const r = await api.analyser(audio, {
        ...options,
        ...(context ? {
          professeur: context.professeur,
          classe: context.classe,
          matiere: context.matiere,
          salle: context.salle,
          seance: `${context.semestre} · ${context.semaine} · ${context.jour} ${context.debut}–${context.fin}`,
        } : {}),
      });
      setResult(r);
      setSelected(0);
      setPage("Audio Analysis");
      await refresh();
      setNotice({
        text: "Analyse terminée. Les capacités indisponibles sont signalées ci-dessous.",
      });
    });
  const loadDemoSample = () =>
    run(async () => {
      const response = await fetch("/voicescope-demo.wav");
      if (!response.ok) {
        throw new Error("Impossible de charger l’échantillon de démonstration.");
      }
      const sample = await response.blob();
      if (!sample.size) {
        throw new Error("L’échantillon de démonstration est vide.");
      }
      setAudio(new File([sample], "voicescope-demo.wav", { type: "audio/wav" }));
      setResult(null);
      setSelected(0);
      setLiveTranscript([]);
      setLiveLanguage(null);
      setLiveSpeaker("En attente");
      setPage("Audio Analysis");
      setNotice({
        text: "Échantillon synthétique chargé. Il vérifie le flux, pas la qualité d’identification réelle.",
      });
    });
  const transcribeLive = async (blob, { offset }) => {
    setLiveBusy(true);
    try {
      const data = await api.transcrireDirect(blob, options, offset);
      setLiveLanguage(data.langue || options.langue);
      setLiveSpeaker(data.speaker?.locuteur || "Inconnue");
      if (data.warnings?.length) {
        setNotice({ error: true, text: data.warnings.join(" ") });
      }
      if (data.segments.length) {
        setLiveTranscript((current) => [...current, ...data.segments]);
      }
    } finally {
      setLiveBusy(false);
    }
  };
  const add = () =>
    run(async () => {
      const r = await api.ajouter(name.trim(), voice);
      setPeople(r.personnes);
      setVoice(null);
      setNotice({ text: `Échantillon ajouté pour ${r.nom}.` });
    });
  const addSchedule = () => {
    if (!scheduleDraft.professeur.trim() || !scheduleDraft.classe.trim() || !scheduleDraft.matiere.trim()) return;
    setSchedule([...schedule, { ...scheduleDraft, id: crypto.randomUUID() }]);
    setScheduleDraft({ ...scheduleDraft, professeur: "", classe: "", matiere: "", salle: "" });
  };
  const a = result?.acoustics,
    frame = result?.niveaux[selected];
  const unavailableModels = Object.entries(status?.models || {}).filter(
    ([, model]) => !model.ok || model.degraded,
  );
  const traffic = frame
    ? frame.dbfs >= result.options.high_dbfs
      ? "red"
      : frame.dbfs >= result.options.moderate_dbfs
        ? "orange"
        : "green"
    : "off";
  const dominantSpeaker = result?.statistics
    .filter((s) => s.nom !== "Inconnu")
    .sort((x, y) => y.secondes - x.secondes)[0]?.nom;
  const speakingRanking = [...(result?.statistics || [])].sort(
    (a, b) => b.secondes - a.secondes,
  );
  const noiseLeader = result?.locuteur_bruit_principal;
  const speakerSummary =
    noiseLeader ||
    dominantSpeaker ||
    (result
      ? result.statistics.some((s) => s.nom === "Inconnu")
        ? "Inconnu"
        : "Aucune voix détectée"
      : "—");
  const empty = (
    <div className="empty">
      <AudioLines size={40} />
      <h2>Votre salle de classe, en perspective.</h2>
      <p>
        Importez ou enregistrez une séance pour explorer le son, les voix et les
        interventions.
      </p>
      <button className="btn primary" onClick={() => setPage("Audio Analysis")}>
        Analyser un enregistrement <ArrowUpRight size={16} />
      </button>
    </div>
  );
  const settings = (
    <section className="card">
      <h2>Paramètres d'analyse</h2>
      <p className="hint">
        Appliqués à la prochaine analyse. Les résultats existants conservent
        leurs paramètres.
      </p>
      <div className="settings-grid">
        <label className="field">
          Modèle Whisper
          <select
            value={options.modele}
            onChange={(e) => setOptions({ ...options, modele: e.target.value })}
          >
            {["tiny", "base", "small"].map((x) => (
              <option key={x}>{x}</option>
            ))}
          </select>
        </label>
        <label className="field">
          Langue
          <select
            value={options.langue}
            onChange={(e) => setOptions({ ...options, langue: e.target.value })}
          >
            {Object.entries({
              fr: "Français",
              en: "English",
              ar: "العربية",
              darija: "الدارجة المغربية",
              es: "Español",
              auto: "Automatique",
            }).map(([v, l]) => (
              <option value={v} key={v}>
                {l}
              </option>
            ))}
          </select>
        </label>
        {Object.entries({
          seuil: ["Seuil minimal d'attribution vocale", 0, 1, 0.01],
          ecart: ["Marge signalée entre profils proches", 0, 1, 0.01],
          fenetre: ["Fenêtre vocale (secondes)", 1, 10, 0.5],
          sound_threshold: ["Score YAMNet minimal", 0, 1, 0.05],
          moderate_dbfs: ["Seuil orange (dBFS)", -120, 0, 1],
          high_dbfs: ["Seuil rouge (dBFS)", -120, 0, 1],
          alert_seconds: ["Dépassement consécutif (secondes)", 0.25, 60, 0.25],
        }).map(([key, [label, min, max, step]]) => (
          <label className="field" key={key}>
            {label}
            <input
              type="number"
              min={min}
              max={max}
              step={step}
              value={options[key]}
              onChange={(e) =>
                setOptions({ ...options, [key]: Number(e.target.value) })
              }
            />
          </label>
        ))}
      </div>
      <p className="hint">
        Un profil est nommé si son score atteint le seuil minimal (avec une
        tolérance de 0,10, sans descendre sous 0,62). Si deux profils sont
        proches et dépassent ce seuil, le meilleur score est retenu ; sinon,
        le résultat est « Inconnu ».
      </p>
      <label>
        <input
          type="checkbox"
          checked={options.stt}
          onChange={(e) => setOptions({ ...options, stt: e.target.checked })}
        />{" "}
        Transcription automatique
      </label>
      <label>
        <input
          type="checkbox"
          checked={options.classification}
          onChange={(e) =>
            setOptions({ ...options, classification: e.target.checked })
          }
        />{" "}
        Classification YAMNet
      </label>
      <p className="hint">
        Le niveau numérique dépend du microphone et de son gain. Il ne mesure
        pas le niveau acoustique en dB SPL.
      </p>
    </section>
  );
  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-icon">
            <AudioLines />
          </span>
          <div>
            VoiceScope <b>AI</b>
            <small>CLASSROOM INTELLIGENCE</small>
          </div>
        </div>
        <div className="nav-caption">WORKSPACE</div>
        <nav>
          {navigation.map(([label, Icon]) => (
            <button
              key={label}
              aria-current={page === label ? "page" : undefined}
              className={page === label ? "active" : ""}
              onClick={() => setPage(label)}
            >
              <Icon size={19} />
              {label}
            </button>
          ))}
        </nav>
        <div className="privacy">
          <ShieldCheck size={22} />
          <strong>Votre espace local</strong>
          <p>
            Les enregistrements sont traités ici. Profils et dix dernières
            analyses restent sur disque.
          </p>
        </div>
        <div className="connection">
          <i className={status ? "online" : ""} />
          {status ? "API connectée" : "API hors ligne"}
          <button className="link" onClick={refresh}>
            Actualiser
          </button>
        </div>
      </aside>
      <main>
        <header>
          <div>
            <div className="eyebrow">WORKSPACE / {page.toUpperCase()}</div>
            <h1>{page}</h1>
            <p>
              Analyse d'enregistrement · Intelligence acoustique pour la classe
            </p>
          </div>
          <span className="session-badge">
            <span className="dot" />{" "}
            {result ? "Séance analysée" : "Nouvelle séance"}
          </span>
        </header>
        {notice && (
          <div
            role={notice.error ? "alert" : "status"}
            className={`notice ${notice.error ? "error" : ""}`}
          >
            {notice.text}
            <button
              className="link"
              aria-label="Fermer la notification"
              onClick={() => setNotice(null)}
            >
              ×
            </button>
          </div>
        )}
        {status && !status.ready && (
          <div className="notice error" role="alert">
            <div>
              <strong>Démo non prête : un ou plusieurs modèles sont indisponibles.</strong>
              {unavailableModels.length > 0 ? (
                <ul>
                  {unavailableModels.map(([name, model]) => (
                    <li key={name}>
                      {name}: {model.error || model.detail || "indisponible"}
                    </li>
                  ))}
                </ul>
              ) : (
                <div>Le contrôle des modèles n'a pas confirmé leur disponibilité.</div>
              )}
            </div>
            <button className="link" onClick={refresh}>Réessayer</button>
          </div>
        )}
        {busy && (
          <div className="notice" role="status">
            Traitement en cours… Le premier chargement des modèles peut prendre
            plusieurs minutes.
          </div>
        )}
        {result?.warnings.map((w) => (
          <div className="notice warning" role="status" key={w}>
            {w}
          </div>
        ))}
        {page === "Schedule" && (
          <>
            <section className="card">
              <h2>Ajouter une séance à l’emploi du temps</h2>
              <p className="hint">Ces informations sont facultatives et restent dans votre navigateur.</p>
              <div className="settings-grid">
                {[["professeur", "Professeur"], ["classe", "Classe"], ["matiere", "Matière"], ["salle", "Salle"]].map(([key, label]) => (
                  <label className="field" key={key}>{label}
                    <input value={scheduleDraft[key]} onChange={(e) => setScheduleDraft({ ...scheduleDraft, [key]: e.target.value })} placeholder={label} />
                  </label>
                ))}
                <label className="field">Jour
                  <select value={scheduleDraft.jour} onChange={(e) => setScheduleDraft({ ...scheduleDraft, jour: e.target.value })}>
                    {["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi"].map((d) => <option key={d}>{d}</option>)}
                  </select>
                </label>
                <label className="field">Semestre
                  <select value={scheduleDraft.semestre} onChange={(e) => setScheduleDraft({ ...scheduleDraft, semestre: e.target.value })}>
                    <option>Semestre 1</option><option>Semestre 2</option>
                  </select>
                </label>
                <label className="field">Semaine
                  <select value={scheduleDraft.semaine} onChange={(e) => setScheduleDraft({ ...scheduleDraft, semaine: e.target.value })}>
                    <option>Toutes</option><option>Semaine 1</option><option>Semaine 2</option>
                  </select>
                </label>
                <label className="field">Début
                  <input type="time" value={scheduleDraft.debut} onChange={(e) => setScheduleDraft({ ...scheduleDraft, debut: e.target.value })} />
                </label>
                <label className="field">Fin
                  <input type="time" value={scheduleDraft.fin} onChange={(e) => setScheduleDraft({ ...scheduleDraft, fin: e.target.value })} />
                </label>
              </div>
              <button className="btn primary" onClick={addSchedule}>Ajouter la séance</button>
            </section>
            <section className="card">
              <h2>Mes séances</h2>
              {!schedule.length && <p className="empty-text">Aucune séance enregistrée.</p>}
              {schedule.map((s) => (
                <div className="schedule-row" key={s.id}>
                  <div><strong>{s.matiere}</strong><span>{s.classe} · {s.professeur} · {s.salle || "Salle non précisée"}</span></div>
                  <div><b>{s.jour}</b> {s.debut}–{s.fin}</div>
                  <button className="link" onClick={() => setSchedule(schedule.filter((x) => x.id !== s.id))}><Trash2 size={15} /> Supprimer</button>
                </div>
              ))}
            </section>
          </>
        )}
        {page === "Voice Profiles" && (
          <>
            <div className="section-title">
              <div>
                <h2>Donnez un nom à chaque voix</h2>
                <p>Trois personnes, plusieurs échantillons par profil.</p>
              </div>
            </div>
            <div className="profile-grid">
              {people.map((p, i) => (
                <section className="card profile" key={p.nom}>
                  <span className="avatar" style={{ color: colors[i] }}>
                    {p.nom[0].toUpperCase()}
                  </span>
                  <h2>{p.nom}</h2>
                  <p>{p.echantillons} empreinte(s) vocales</p>
                  <button className="btn" onClick={() => setName(p.nom)}>
                    Ajouter un échantillon
                  </button>
                  <button
                    className="link"
                    disabled={busy}
                    onClick={() => {
                      if (
                        window.confirm(
                          `Supprimer définitivement le profil ${p.nom} ?`,
                        )
                      )
                        run(async () => setPeople(await api.supprimer(p.nom)));
                    }}
                  >
                    <Trash2 size={14} /> Supprimer
                  </button>
                </section>
              ))}
            </div>
            <section className="card">
              <h2>Enregistrer un profil vocal</h2>
              <p className="hint">
                Avec l'accord de la personne, enregistrez 10 à 15 secondes de
                parole seule et claire. Une empreinte est calculée par tranche
                complète de 3 secondes. Ajoutez plusieurs prises avec des
                phrases différentes.
              </p>
              <label className="field">
                Nom
                <input
                  maxLength={40}
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="Nom de la personne"
                />
              </label>
              <AudioInput value={voice} onChange={setVoice} />
              <button
                className="btn primary"
                disabled={busy || !voice || !name.trim()}
                onClick={add}
              >
                Enregistrer l'empreinte
              </button>
            </section>
            <section className="card">
              <h2>Sauvegarder les profils</h2>
              <p className="hint">
                Les fichiers exportés contiennent des données biométriques non
                chiffrées. Conservez-les dans un emplacement privé.
              </p>
              <div className="row">
                <a className="btn" href="/api/voix/export" download>
                  Exporter les profils
                </a>
                <label className="btn file-label">
                  Importer les profils
                  <input
                    type="file"
                    accept=".json"
                    disabled={busy}
                    onChange={(e) => {
                      const f = e.target.files[0];
                      e.target.value = "";
                      if (f) run(async () => setPeople(await api.importer(f)));
                    }}
                  />
                </label>
              </div>
            </section>
          </>
        )}
        {page === "Audio Analysis" && (
          <>
            <section className="card upload">
              <span className="upload-icon">
                <AudioLines size={32} />
              </span>
              <h2>Écouter. Comprendre. Analyser.</h2>
              <p>
                Enregistrez une séance ou importez un fichier audio. Maximum : 5
                minutes / 32 Mio.
              </p>
              <div className="row">
                <button
                  className="btn"
                  disabled={busy}
                  onClick={loadDemoSample}
                >
                  Charger l’échantillon de démonstration
                </button>
                <span className="hint">
                  Extrait synthétique de secours, non représentatif des voix de la classe.
                </span>
              </div>
              <label className="field">
                Séance associée <span className="hint">(optionnel)</span>
                <select value={selectedSchedule} onChange={(e) => setSelectedSchedule(e.target.value)}>
                  <option value="">Analyse libre, sans emploi du temps</option>
                  {schedule.map((s) => <option value={s.id} key={s.id}>{s.jour} {s.debut} · {s.matiere} · {s.classe}</option>)}
                </select>
              </label>
              <AudioInput
                value={audio}
                onChange={setAudio}
                onRecordingStart={() => {
                  setLiveTranscript([]);
                  setLiveLanguage(null);
                  setLiveSpeaker("En attente");
                }}
                onLiveChunk={options.stt ? transcribeLive : null}
              />
              <section className="live-transcript" aria-live="polite">
                <div className="section-title">
                  <h3>Transcription directe</h3>
                  <div className="live-transcript-status">
                    <span className={`live-speaker ${liveSpeaker === "Inconnue" ? "unknown" : ""}`}>
                      Locuteur : <strong>{liveBusy ? "Analyse…" : liveSpeaker}</strong>
                    </span>
                    <span className={`pill ${liveBusy ? "processing" : ""}`}>
                      {liveBusy ? "Transcription…" : liveLanguage || "En attente"}
                    </span>
                  </div>
                </div>
                {!liveTranscript.length ? (
                  <p className="hint">
                    Le texte apparaîtra ici pendant que vous parlez, par blocs
                    d’environ cinq secondes. Le direct utilise Whisper tiny ;
                    l’analyse finale utilise le modèle choisi dans Settings.
                  </p>
                ) : (
                  liveTranscript.map((segment, index) => (
                    <article className="live-transcript-line" key={`${segment.debut}-${index}`}>
                      <time>{clock(segment.debut)}</time>
                      <div>
                        <strong className={segment.locuteur === "Inconnue" ? "unknown-speaker" : ""}>
                          {segment.locuteur || "Inconnue"}
                        </strong>
                        <p dir="auto">{segment.texte}</p>
                      </div>
                    </article>
                  ))
                )}
              </section>
              <button
                className="btn primary"
                disabled={!audio || busy}
                onClick={analyse}
              >
                <Play size={16} />
                {busy ? "Analyse en cours…" : "Lancer l’analyse"}
              </button>
              <span className="hint">
                La voix et la transcription sont suivies pendant l’enregistrement.
                L’identification des personnes et les statistiques complètes sont
                finalisées après avoir cliqué sur « Lancer l’analyse ».
              </span>
            </section>
            {result && (
              <>
                <section className="card">
                  <div className="section-title">
                    <h2>Transcription finalisée</h2>
                    <span className="pill">{result.langue || "Indisponible"}</span>
                  </div>
                  {!result.transcriptions.length && (
                    <p className="empty-text">Aucune transcription disponible.</p>
                  )}
                  {result.transcriptions.map((segment, index) => (
                    <article className="conversation" key={index}>
                      <span className="avatar">{segment.locuteur[0]}</span>
                      <div>
                        <strong>{segment.locuteur}</strong>
                        <time>{clock(segment.debut)} – {clock(segment.fin)}</time>
                        <p dir="auto">{segment.texte}</p>
                      </div>
                    </article>
                  ))}
                </section>
                <AcousticPanels a={a} />
              </>
            )}
          </>
        )}
        {page === "Overview" && (
          <>
            <section className="welcome">
              <div className="eyebrow">CHAQUE VOIX COMPTE</div>
              <h2>
                Une nouvelle façon
                <br />
                d'écouter votre classe.
              </h2>
              <p>Des signaux aux échanges : explorez votre séance.</p>
              <button
                className="btn primary"
                onClick={() => setPage("Audio Analysis")}
              >
                Nouvelle analyse <ArrowUpRight size={17} />
              </button>
              <Activity className="welcome-art" aria-hidden="true" />
            </section>
            <div className="kpis">
              {[
                ["Niveau moyen", number(a?.dbfs, " dBFS")],
                ["Fréquence dominante", number(a?.dominant_hz, " Hz", 0)],
                ["Voix la plus sonore", speakerSummary],
                ["Durée analysée", result ? clock(result.duree) : "—"],
                [
                  "Dépassements durables",
                  result ? String(result.alerts.length) : "—",
                ],
              ].map(([label, value]) => (
                <div className="kpi" key={label}>
                  <span>{label}</span>
                  <strong>{value}</strong>
                </div>
              ))}
            </div>
            {result ? (
              <>
                <section className="card">
                  <h2>Temps de parole par personne</h2>
                  <Participation data={result.statistics} />
                  <p className="hint">
                    Estimation fondée sur les segments parlés ; les voix non
                    attribuées apparaissent sous « Inconnu ».
                  </p>
                </section>
                <div className="two-col">
                  <section className="card">
                    <h2>Niveau sonore numérique</h2>
                    <SignalChart
                      data={result.niveaux}
                      x="t"
                      y="dbfs"
                      unit="dBFS"
                    />
                    <label className="field">
                      Explorer le temps : {clock(frame?.t || 0)}
                      <input
                        type="range"
                        min={0}
                        max={result.niveaux.length - 1}
                        value={selected}
                        onChange={(e) => setSelected(Number(e.target.value))}
                      />
                    </label>
                  </section>
                  <section className="card">
                    <h2>État du segment sélectionné</h2>
                    <div className="traffic">
                      {["green", "orange", "red"].map((c) => (
                        <span key={c} className={traffic === c ? c : ""} />
                      ))}
                    </div>
                    <strong className="large">
                      {number(frame?.dbfs, " dBFS")}
                    </strong>
                    <p>
                      {
                        {
                          green: "Calme",
                          orange: "Modéré",
                          red: "Seuil dépassé",
                        }[traffic]
                      }
                    </p>
                    <p className="hint">
                      Alerte à partir de {result.options.high_dbfs} dBFS pendant{" "}
                      {result.options.alert_seconds} s consécutives.
                    </p>
                    {result.alerts.map((v, i) => (
                      <div className="notice warning" key={i}>
                        {clock(v.debut)} – {clock(v.fin)} : dépassement
                      </div>
                    ))}
                  </section>
                </div>
                <AcousticPanels a={a} />
              </>
            ) : (
              empty
            )}
          </>
        )}
        {page === "Transcription" &&
          (result ? (
            <section className="card">
              <div className="section-title">
                <h2>La conversation</h2>
                <span className="pill">
                  {result.langue || "Langue indisponible"}
                </span>
              </div>
              <p className="hint">
                Attribution prudente ; une phrase couvrant plusieurs voix reste
                indéterminée.
              </p>
              {!result.transcriptions.length && (
                <p className="empty-text">
                  Aucune transcription disponible pour cette séance.
                </p>
              )}
              {result.transcriptions.map((s, i) => (
                <article className="conversation" key={i}>
                  <span
                    className="avatar"
                    style={{
                      color:
                        colors[
                          Math.max(
                            0,
                            people.findIndex((p) => p.nom === s.locuteur),
                          ) % 3
                        ],
                    }}
                  >
                    {s.locuteur[0]}
                  </span>
                  <div>
                    <strong>{s.locuteur}</strong>
                    <time>
                      {clock(s.debut)} – {clock(s.fin)}
                    </time>
                    <p dir="auto">{s.texte}</p>
                    {s.raison && <span className="uncertain">{s.raison}</span>}
                    {s.scores && (
                      <p className="hint">
                        Similarités :{" "}
                        {Object.entries(s.scores)
                          .map(([n, v]) => `${n} ${v.toFixed(3)}`)
                          .join(" · ")}
                      </p>
                    )}
                  </div>
                </article>
              ))}
            </section>
          ) : (
            empty
          ))}
        {page === "Analytics" && (
          <>
            {result ? (
              <>
                <div className="two-col">
                  <section className="card">
                    <h2>Qui produit le plus de bruit vocal ?</h2>
                    <div className="noise-leader">
                      <strong>
                        {result.locuteur_bruit_principal ||
                          (result.statistics.some((s) => s.nom === "Inconnu")
                            ? "Inconnu"
                            : "Aucune voix détectée")}
                      </strong>
                      {result.locuteur_bruit_principal && (() => {
                        const leader = result.statistics.find(
                          (s) => s.nom === result.locuteur_bruit_principal,
                        );
                        return leader ? (
                          <span>
                            {number(leader.part_bruit, " % de l’énergie vocale")} · moyenne {number(leader.niveau_moyen_dbfs, " dBFS")}
                          </span>
                        ) : null;
                      })()}
                    </div>
                    <p className="hint">
                      Estimation basée sur l’énergie des segments attribués à chaque profil vocal.
                    </p>
                    <h2>Classement : qui a parlé le plus ?</h2>
                    <Participation data={result.statistics} />
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>Rang</th>
                            <th>Personne</th>
                            <th>Temps de parole</th>
                            <th>Participation</th>
                            <th>Prises</th>
                            <th>Énergie vocale</th>
                          </tr>
                        </thead>
                        <tbody>
                          {speakingRanking.map((s, index) => (
                            <tr key={s.nom}>
                              <td>{index + 1}</td>
                              <td>
                                {s.nom}
                                {index === 0 && (
                                  <span className="pill">Plus de parole</span>
                                )}
                              </td>
                              <td>{number(s.secondes, " s")}</td>
                              <td>{number(s.participation, " %")}</td>
                              <td>{s.prises}</td>
                              <td>{number(s.part_bruit, " %")}</td>
                            </tr>
                          ))}
                          {!speakingRanking.length && (
                            <tr>
                              <td colSpan="6">Aucune parole détectée.</td>
                            </tr>
                          )}
                        </tbody>
                      </table>
                    </div>
                    <p className="hint">
                      Classement décroissant selon le temps de parole estimé.
                      Les voix inconnues et indéterminées restent incluses ;
                      silences exclus.
                    </p>
                  </section>
                  <section className="card">
                    <h2>Catégories sonores</h2>
                    <Categories events={result.events} />
                    <p className="hint">
                      {result.classifier} · scores du modèle, non calibrés. Pas
                      d'inférence sur la cause d'un bruit.
                    </p>
                  </section>
                </div>
                <section className="card">
                  <h2>Timeline des interventions</h2>
                  <div className="table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>Intervalle</th>
                          <th>Locuteur</th>
                          <th>Similarités cosinus</th>
                          <th>Observation</th>
                        </tr>
                      </thead>
                      <tbody>
                        {result.segments.map((s, i) => (
                          <tr key={i}>
                            <td>
                              {clock(s.debut)} – {clock(s.fin)}
                            </td>
                            <td>{s.locuteur}</td>
                            <td>
                              {s.scores
                                ? Object.entries(s.scores)
                                    .map(([n, v]) => `${n}: ${v.toFixed(3)}`)
                                    .join(" / ")
                                : "—"}
                            </td>
                            <td>{s.raison || "Attribution estimée"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </section>
                <section className="card">
                  <h2>Événements sonores</h2>
                  <div className="event-list">
                    {result.events.map((e, i) => (
                      <div className="event" key={i}>
                        <time>
                          {clock(e.debut)} – {clock(e.fin)}
                        </time>
                        <strong>{e.categorie}</strong>
                        <span>score {e.score.toFixed(3)}</span>
                      </div>
                    ))}
                    {!result.events.length && (
                      <p>Aucun résultat de classification disponible.</p>
                    )}
                  </div>
                </section>
              </>
            ) : (
              empty
            )}
            <section className="card">
              <h2>Historique de cette session serveur</h2>
              <p className="hint">
                Les 10 dernières analyses, en mémoire seulement. Exportez les
                résultats avant de fermer le serveur.
              </p>
              {history.map((h) => (
                <div className="row" key={h.id}>
                  <button
                    className="btn"
                    disabled={busy}
                    onClick={() =>
                      run(async () => {
                        setResult(await api.session(h.id));
                        setSelected(0);
                      })
                    }
                  >
                    {new Date(h.date).toLocaleString()} · {clock(h.duree)}
                  </button>
                  <button
                    className="link"
                    aria-label="Supprimer cette analyse"
                    onClick={() =>
                      run(async () => {
                        await api.deleteSession(h.id);
                        if (result?.id === h.id) setResult(null);
                        await refresh();
                      })
                    }
                  >
                    <Trash2 size={16} />
                  </button>
                </div>
              ))}
            </section>
          </>
        )}
        {page === "Reports" &&
          (result ? (
            <>
              <section className="card">
                <h2>Emportez votre analyse</h2>
                <p>
                  Rapport de la séance du{" "}
                  {new Date(result.date).toLocaleString()} ·{" "}
                  {clock(result.duree)}
                </p>
                <div className="report-grid">
                  {[
                    ["pdf", "Rapport complet"],
                    ["txt", "Transcription"],
                    ["csv", "Données tabulaires"],
                    ["json", "Résultats structurés"],
                  ].map(([ext, label]) => (
                    <button
                      className="report"
                      key={ext}
                      onClick={() => run(() => api.download(result.id, ext))}
                      disabled={busy}
                    >
                      <FileDown />
                      <strong>{ext.toUpperCase()}</strong>
                      <span>{label}</span>
                    </button>
                  ))}
                </div>
              </section>
              <section className="card">
                <h2>Lire les résultats avec prudence</h2>
                {result.limitations.map((l) => (
                  <p key={l}>{l}</p>
                ))}
              </section>
            </>
          ) : (
            empty
          ))}
        {page === "Settings" && (
          <>
            {settings}
            <section className="card">
              <h2>Disponibilité réelle des modèles</h2>
              <p>
                {status?.ready
                  ? "Tous les modèles ont réussi un test d'inférence."
                  : "Un ou plusieurs modèles ont échoué ou utilisent un mode de secours."}
              </p>
              {Object.entries(status?.models || {}).map(([name, model]) => (
                <p key={name}>
                  {name}: {model.ok && !model.degraded ? "OK" : "ERREUR"}
                  {model.seconds != null ? ` · ${model.seconds}s` : ""}
                  {model.error ? ` · ${model.error}` : ""}
                  {model.detail ? ` · ${model.detail}` : ""}
                </p>
              ))}
            </section>
          </>
        )}
        <footer>
          VoiceScope AI · Classroom Audio Analytics{" "}
          <span>Signal numérique · Données locales</span>
        </footer>
      </main>
    </div>
  );
}
function AcousticPanels({ a }) {
  return (
    <div className="two-col">
      <section className="card">
        <h2>Waveform</h2>
        <SignalChart
          data={a.waveform}
          x="t"
          y="max"
          second="min"
          unit="amplitude"
        />
      </section>
      <section className="card">
        <h2>Distribution des fréquences</h2>
        <SignalChart data={a.spectrum} x="hz" y="power_db" unit="dB/Hz" />
        <p className="hint">
          Centroïde FFT : {number(a.centroid_hz, " Hz")} · RMS :{" "}
          {number(a.rms, "", 4)}
        </p>
      </section>
      <section className="card wide">
        <h2>Spectrogramme STFT</h2>
        <Spectrogram data={a.spectrogram} />
        <p className="hint">
          Amplitude spectrale numérique · Fenêtre Hann 512 échantillons · Pas
          256 · pics conservés par groupe temporel.
        </p>
      </section>
    </div>
  );
}
