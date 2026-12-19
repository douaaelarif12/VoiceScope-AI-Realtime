import { useEffect, useRef, useState, lazy, Suspense } from "react";
import {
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
  GitCompareArrows,
} from "lucide-react";
import AudioInput from "./AudioInput.jsx";
import SessionScore from "./SessionScore.jsx";
import Comparison from "./Comparison.jsx";
import { api } from "./api.js";
import soundNames from "../../services/assets/sons_fr.json";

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
  ["Comparison", GitCompareArrows],
  ["Reports", FileDown],
  ["Schedule", CalendarDays],
  ["Settings", Settings],
];
// Page keys stay stable; only the displayed names are French.
const PAGE_LABELS = {
  Overview: "Accueil",
  "Voice Profiles": "Profils vocaux",
  "Audio Analysis": "Analyse audio",
  Transcription: "Transcription",
  Analytics: "Statistiques",
  Comparison: "Comparaison",
  Reports: "Rapports",
  Schedule: "Emploi du temps",
  Settings: "Paramètres",
};
const defaults = {
  stt: true,
  modele: "base",
  langue: "fr",
  fenetre: 3,
  seuil: null,
  ecart: null,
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
const LANGUAGES = {
  fr: "Français",
  darija_fr: "Darija + français (mélangés)",
  darija: "Darija marocaine (الدارجة)",
  ar: "Arabe standard (العربية)",
  en: "Anglais",
  es: "Espagnol",
  auto: "Détection automatique",
};
const DIALECT = new Set(["darija", "darija_fr"]);
const colors = ["#1C1917", "#C2410C", "#0F766E", "#1E3A8A", "#B45309", "#7C3AED", "#BE185D", "#4D7C0F"];
const pageMeta = {
  Overview: ["Console d'observation", "Synthèse acoustique et participation", "Suivi du niveau sonore, des fréquences dominantes et des prises de parole en salle de classe."],
  "Voice Profiles": ["Empreintes ECAPA-TDNN", "Profils vocaux", "Empreintes vocales de référence pour l'identification des locuteurs, sans limite de nombre."],
  "Audio Analysis": ["Studio de capture · 16 kHz", "Analyse audio", "Enregistrez une séance en direct ou importez un fichier audio pour lancer la transcription et l'identification des locuteurs."],
  Transcription: ["Whisper + ECAPA", "Transcription", "Dialogue horodaté par locuteur, avec scores de similarité et raison de chaque « Inconnue »."],
  Analytics: ["Participation et sons", "Statistiques", "Temps de parole, énergie vocale, catégories sonores et historique local des analyses."],
  Comparison: ["Évolution", "Comparaison", "Mettez plusieurs séances côte à côte : qui parle, combien de temps, et ce qui change."],
  Reports: ["Exports", "Rapports", "Téléchargez le rapport de la séance en PDF, TXT, CSV ou JSON."],
  Schedule: ["Organisation", "Emploi du temps", "Séances de cours enregistrées dans ce navigateur, pour rattacher une analyse à un cours."],
  Settings: ["Paramètres d'analyse", "Paramètres", "Modèles, langue, règles d'identification vocale et seuils acoustiques."],
};

export default function App() {
  const [page, setPage] = useState("Overview"),
    [status, setStatus] = useState(null),
    [people, setPeople] = useState([]);
  const [consent, setConsent] = useState(false);
  const [name, setName] = useState(""),
    [voice, setVoice] = useState(null),
    [audio, setAudio] = useState(null),
    [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false),
    [notice, setNotice] = useState(null),
    [history, setHistory] = useState([]),
    [selected, setSelected] = useState(0);
  const activeRuns = useRef(0);
  const [liveDraft, setLiveDraft] = useState("");
  const liveLines = useRef(null);
  const liveSession = useRef(null);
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
  const refresh = async (verifier = false) => {
    try {
      const [s, p, h] = await Promise.all([
        api.etat(verifier),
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
  // Each page opens at the top (the navigation bar stays sticky).
  useEffect(() => {
    window.scrollTo({ top: 0 });
  }, [page]);
  useEffect(() => {
    refresh();
  }, []);
  // Models warm up in the background: poll the cached status until done.
  useEffect(() => {
    if (!status?.warming) return undefined;
    const timer = setTimeout(() => refresh(), 5000);
    return () => clearTimeout(timer);
  }, [status]);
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
      // The last live phrase may still be running: the server does one job at a time.
      await liveSession.current;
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
  useEffect(() => {
    // Keep the newest words in view.
    if (liveLines.current) liveLines.current.scrollTop = liveLines.current.scrollHeight;
  }, [liveTranscript, liveDraft]);
  const transcribeLive = async (blob, { offset, provisoire, rapide }) => {
    if (provisoire) {
      const data = await api.transcrireDirect(blob, options, offset, { provisoire });
      setLiveDraft(data.segments.map((s) => s.texte).join(" "));
      return;
    }
    setLiveBusy(true);
    try {
      const data = await api.transcrireDirect(blob, options, offset, { rapide });
      setLiveLanguage(data.langue || options.langue);
      if (data.warnings?.length) {
        setNotice({ error: true, text: data.warnings.join(" ") });
      }
      if (data.segments.length) {
        // A silent block keeps the last decision instead of showing "Inconnue".
        setLiveSpeaker(data.speaker?.locuteur || "Inconnue");
        setLiveTranscript((current) => [...current, ...data.segments]);
      }
    } finally {
      setLiveDraft("");
      setLiveBusy(false);
    }
  };
  const add = () =>
    run(async () => {
      const r = await api.ajouter(name.trim(), voice, consent);
      setPeople(r.personnes);
      setVoice(null);
      setConsent(false);
      const profile = r.personnes.find((p) => p.nom.toLowerCase() === r.nom.toLowerCase());
      setNotice({
        text: profile?.pret
          ? `Échantillon ajouté : le profil ${r.nom} est prêt.`
          : `Échantillon ajouté pour ${r.nom} : encore ${profile?.secondes_manquantes ?? "?"} s de voix à enregistrer.`,
      });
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
    .filter((s) => s.nom !== "Inconnue")
    .sort((x, y) => y.secondes - x.secondes)[0]?.nom;
  const speakingRanking = [...(result?.statistics || [])].sort(
    (a, b) => b.secondes - a.secondes,
  );
  const noiseLeader = result?.locuteur_bruit_principal;
  const speakerSummary =
    noiseLeader ||
    dominantSpeaker ||
    (result
      ? result.statistics.some((s) => s.nom === "Inconnue")
        ? "Inconnue"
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
  const pipeline = [
    ["Capter", "Micro ou fichier, converti en 16 kHz mono dans le navigateur."],
    ["Repérer la parole", "Silero VAD sépare la voix des silences."],
    ["Transcrire", "Whisper écrit chaque phrase, horodatée."],
    ["Reconnaître les voix", "ECAPA compare chaque passage aux profils, sinon « Inconnue »."],
    ["Écouter la salle", "YAMNet repère applaudissements, rires, coups…"],
    ["Rendre compte", "Rapport PDF, TXT, CSV ou JSON, généré sur ce poste."],
  ];
  const welcome = (
    <section className="welcome">
      <div className="welcome-copy">
        <h2>Votre classe, lue comme une partition.</h2>
        <p>
          VoiceScope écoute une séance, repère qui parle et quand, transcrit
          les échanges et mesure l'ambiance sonore. Tout reste sur cet
          ordinateur.
        </p>
        <div className="row">
          <button className="btn primary" onClick={() => setPage("Audio Analysis")}>
            Analyser une séance
          </button>
          <button className="btn" onClick={() => setPage("Voice Profiles")}>
            Enregistrer une voix
          </button>
        </div>
      </div>
      <ol className="pipeline" aria-label="Étapes de l'analyse">
        {pipeline.map(([title, text]) => (
          <li key={title}>
            <strong>{title}</strong>
            <span>{text}</span>
          </li>
        ))}
      </ol>
    </section>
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
            {Object.entries(LANGUAGES).map(([v, l]) => (
              <option value={v} key={v}>
                {l}
              </option>
            ))}
          </select>
        </label>
        {Object.entries({
          seuil: [`Seuil d'attribution vocale (vide = calibré${status?.seuil_calibre ? ` ${status.seuil_calibre}` : ""})`, 0, 1, 0.01],
          ecart: [`Marge entre les deux meilleurs profils (vide = ${status?.ecart_calibre ?? "calibrée"})`, 0, 1, 0.01],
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
              value={options[key] ?? ""}
              placeholder="automatique"
              onChange={(e) =>
                setOptions({
                  ...options,
                  [key]:
                    e.target.value === "" && (key === "seuil" || key === "ecart")
                      ? null
                      : Number(e.target.value),
                })
              }
            />
          </label>
        ))}
      </div>
      <p className="hint">
        Modèle vocal : {status?.modele_vocal || "…"}. Une voix est nommée
        seulement si son score atteint le seuil, dépasse le deuxième profil
        d'au moins la marge, et si toute la fenêtre confirme la même
        personne. Dans tous les autres cas, le résultat est « Inconnue », avec
        la raison affichée. Laissez les deux champs vides pour utiliser les
        valeurs calibrées (moins de 1 % de noms faux sur le corpus de test) ;
        un seuil plus bas nomme plus souvent, mais se trompe plus souvent.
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
      <header className="topbar">
        <div className="topbar-row">
          <div className="brand">
            <span className="brand-icon">
              <AudioLines size={20} />
            </span>
            <div>
              VoiceScope AI
              <small>Instrument acoustique · classe</small>
            </div>
          </div>
          <button
            className="btn primary cta"
            onClick={() => setPage("Audio Analysis")}
          >
            <span className="cta-dot" /> Nouvelle analyse
          </button>
        </div>
        <nav aria-label="Navigation principale">
          {navigation.map(([label, Icon]) => (
            <button
              key={label}
              aria-current={page === label ? "page" : undefined}
              className={page === label ? "active" : ""}
              onClick={() => setPage(label)}
            >
              <Icon size={16} />
              {PAGE_LABELS[label]}
            </button>
          ))}
        </nav>
      </header>
      <main>
        {!(page === "Overview" && !result) && (
        <div className="page-head">
          <div>
            <div className="eyebrow">
              {pageMeta[page][0]}
              {result && <span className="eyebrow-tag">Séance analysée</span>}
            </div>
            <h1>{pageMeta[page][1]}</h1>
            <p>{pageMeta[page][2]}</p>
          </div>
        </div>
        )}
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
        {status?.storage_warnings?.map((w) => (
          <div className="notice error" role="alert" key={w}>
            {w}
          </div>
        ))}
        {status?.warming && (
          <div className="notice" role="status">
            Préchauffage des modèles en arrière-plan (plusieurs minutes au
            premier lancement). L'analyse sera disponible ensuite.
          </div>
        )}
        {status && !status.ready && !status.warming && (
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
            <button className="link" disabled={busy} onClick={() => run(() => refresh(true))}>
              Revérifier
            </button>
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
                <p>Autant de personnes que nécessaire, plusieurs échantillons par profil.</p>
              </div>
            </div>
            <div className="profile-grid">
              {people.map((p, i) => (
                <section className="card profile" key={p.nom}>
                  <span className="avatar" style={{ color: colors[i % colors.length] }}>
                    {p.nom[0].toUpperCase()}
                  </span>
                  <h2>{p.nom}</h2>
                  <p>{p.echantillons * 3} s de voix enregistrées</p>
                  {!p.compatible ? (
                    <p className="profile-state warn">
                      Créé avec l'ancien modèle vocal : supprimez-le puis
                      réenregistrez cette personne.
                    </p>
                  ) : p.pret ? (
                    <p className="profile-state ok">Prêt pour la reconnaissance</p>
                  ) : (
                    <p className="profile-state warn">
                      Incomplet : encore {p.secondes_manquantes} s de voix à
                      enregistrer. Non utilisé d'ici là.
                    </p>
                  )}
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
                parole : une seule personne, au calme, à la distance habituelle
                du micro. Il faut au moins 6 secondes de parole par prise et{" "}
                {status?.secondes_profil ?? 12} secondes au total avant que le
                profil soit utilisé. L'enregistrement est refusé s'il contient
                plusieurs voix, ou s'il ressemble trop à un autre profil.
                Idéalement, ajoutez une deuxième prise avec le micro de la
                classe.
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
              <label className="consent">
                <input
                  type="checkbox"
                  checked={consent}
                  onChange={(e) => setConsent(e.target.checked)}
                />{" "}
                La personne a donné son accord explicite pour l'enregistrement
                de son empreinte vocale (donnée biométrique), conservée
                localement et supprimable à tout moment.
              </label>
              <button
                className="btn primary"
                disabled={busy || !voice || !name.trim() || !consent}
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
              <label className="field">
                Langue parlée
                <select
                  value={options.langue}
                  onChange={(e) => setOptions({ ...options, langue: e.target.value })}
                >
                  {Object.entries(LANGUAGES).map(([v, l]) => (
                    <option value={v} key={v}>{l}</option>
                  ))}
                </select>
                {DIALECT.has(options.langue) && (
                  <span className="hint">
                    {status?.darija_specialise
                      ? options.langue === "darija_fr"
                        ? "Modèle spécialisé darija actif : chaque passage est envoyé au modèle darija ou au modèle français selon sa langue."
                        : "Modèle spécialisé darija actif (Whisper affiné sur la darija marocaine)."
                      : "Modèle spécialisé darija non installé : transcription approximative. Lancez scripts/download_darija_model.py, et choisissez Whisper « small »."}
                  </span>
                )}
              </label>
              <AudioInput
                value={audio}
                onChange={setAudio}
                onRecordingStart={() => {
                  setLiveDraft("");
                  setLiveTranscript([]);
                  setLiveLanguage(null);
                  setLiveSpeaker("En attente");
                }}
                onLiveChunk={options.stt ? transcribeLive : null}
                liveSession={liveSession}
              />
              <section className="live-transcript" aria-live="polite">
                <div className="section-title">
                  <h3>Transcription directe</h3>
                  <div className="live-transcript-status">
                    <span className={`live-speaker ${liveSpeaker === "Inconnue" ? "unknown" : ""}`}>
                      Locuteur : <strong>{liveSpeaker}</strong>
                    </span>
                    <span className={`pill ${liveDraft || liveBusy ? "processing" : ""}`}>
                      {liveDraft || liveBusy ? "En direct" : liveLanguage || "En attente"}
                    </span>
                  </div>
                </div>
                <div className="live-lines" ref={liveLines}>
                {!liveTranscript.length && !liveDraft ? (
                  <p className="hint">
                    Le texte apparaît ici pendant que vous parlez, d’abord en
                    brouillon. Après une courte pause, la phrase est confirmée
                    avec le nom de la personne.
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
                {liveDraft && (
                  <p className="live-draft" dir="auto">{liveDraft}</p>
                )}
                </div>
              </section>
              <button
                className="btn primary"
                disabled={!audio || busy || status?.warming}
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
                  <SessionContext options={result.options} />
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
            {result && (
              <section className="card score-card">
                <div className="score-head">
                  <div>
                    <h2>Partition de la séance</h2>
                    <p className="hint">
                      Qui a parlé, à quel moment, et avec quelle intensité.
                    </p>
                  </div>
                  <time>
                    {[result.options?.matiere, result.options?.seance].filter(Boolean).join(" · ") || "Durée"} ·{" "}
                    {clock(result.duree)}
                  </time>
                </div>
                <SessionScore result={result} />
              </section>
            )}
            {result && (
            <div className="kpis">
              {[
                ["Niveau moyen", number(a?.dbfs, " dBFS")],
                ["Fréquence dominante", number(a?.dominant_hz, " Hz", 0)],
                ["Énergie vocale la plus forte", speakerSummary],
                ["Durée analysée", result ? clock(result.duree) : "—"],
                [
                  "Dépassements durables",
                  result ? String(result.alerts.length) : "—",
                ],
              ].map(([label, value]) => (
                <div className="kpi" key={label}>
                  <span>{label}</span>
                  <strong className={label.startsWith("Énergie") ? "" : "mono"}>{value}</strong>
                </div>
              ))}
            </div>
            )}
            {result ? (
              <>
                <section className="card">
                  <h2>Temps de parole par personne</h2>
                  <Participation data={result.statistics} />
                  <p className="hint">
                    Estimation fondée sur les segments parlés ; les voix non
                    attribuées apparaissent sous « Inconnue ».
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
              welcome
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
                Attribution prudente : sous le seuil, si deux profils sont trop
                proches, ou si la phrase couvre plusieurs voix, la phrase reste
                « Inconnue », avec la raison affichée.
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
                          ) % colors.length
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
                    <h2>Énergie vocale par profil (indicatif)</h2>
                    <div className="noise-leader">
                      <strong>
                        {result.locuteur_bruit_principal ||
                          (result.statistics.some((s) => s.nom === "Inconnue")
                            ? "Inconnue"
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
                      Énergie des segments attribués à chaque profil : elle mêle
                      temps de parole et distance au micro. Indicateur technique,
                      pas un jugement sur une personne.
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
                    <Categories
                      events={result.events.map((e) => ({
                        ...e,
                        categorie: soundNames[e.categorie] || e.categorie,
                      }))}
                    />
                    <p className="hint">
                      {result.classifier} · scores du modèle, non calibrés. Pas
                      d'inférence sur la cause d'un bruit.
                    </p>
                  </section>
                </div>
                <section className="card">
                  <h2>Chronologie des interventions</h2>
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
                        <strong>{soundNames[e.categorie] || e.categorie}</strong>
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
              <h2>Historique local</h2>
              <p className="hint">
                Les 10 dernières analyses sont conservées sur ce poste (chiffrées
                pour votre compte Windows) et restaurées au redémarrage.
              </p>
              {history.length > 0 && (
                <button
                  className="link"
                  disabled={busy}
                  onClick={() => {
                    if (window.confirm("Supprimer définitivement tout l'historique ?"))
                      run(async () => {
                        await api.deleteAllSessions();
                        setResult(null);
                        await refresh();
                      });
                  }}
                >
                  <Trash2 size={14} /> Tout effacer
                </button>
              )}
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
                    {h.nom} · {clock(h.duree)}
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
        {page === "Comparison" && (
          <Comparison
            history={history}
            busy={busy}
            run={run}
            onAnalyse={() => setPage("Audio Analysis")}
          />
        )}
        {page === "Reports" &&
          (result ? (
            <>
              <section className="card">
                <h2>Emportez votre analyse</h2>
                <p>
                  {result.options?.matiere || result.options?.classe
                    ? `Rapport : ${history.find((h) => h.id === result.id)?.nom || result.options.matiere || result.options.classe}`
                    : `Rapport de la séance analysée le ${new Date(result.date).toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short" })}`}
                  {" · durée "}
                  {clock(result.duree)}
                </p>
                <SessionContextEditor
                  key={result.id}
                  result={result}
                  disabled={busy}
                  onSave={(context) =>
                    run(async () => {
                      setResult(await api.updateContext(result.id, context));
                      await refresh();
                      setNotice({ text: "Informations de la séance enregistrées : elles apparaissent dans les rapports." });
                    })
                  }
                />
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
                {status?.warming
                  ? "Préchauffage en cours…"
                  : status?.ready
                    ? "Tous les modèles ont réussi un test d'inférence (chargement et exécution, pas précision)."
                    : "Un ou plusieurs modèles ont échoué ou utilisent un mode de secours."}
              </p>
              <button
                className="btn"
                disabled={busy || status?.warming}
                onClick={() => run(() => refresh(true))}
              >
                Revérifier les modèles
              </button>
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
          <span>
            <ShieldCheck size={15} /> Traitement local : enregistrements,
            profils et dix dernières analyses restent sur ce poste.
          </span>
          <span>VoiceScope AI · Signal numérique (dBFS)</span>
        </footer>
      </main>
    </div>
  );
}
function SessionContext({ options }) {
  const fields = [
    ["professeur", "Professeur"],
    ["classe", "Classe"],
    ["matiere", "Matière"],
    ["salle", "Salle"],
    ["seance", "Séance"],
  ].filter(([key]) => options?.[key]);
  if (!fields.length) return null;
  return (
    <p className="hint">
      {fields.map(([key, label]) => `${label} : ${options[key]}`).join(" · ")}
    </p>
  );
}
const CONTEXT_FIELDS = [
  ["professeur", "Professeur"],
  ["classe", "Classe"],
  ["matiere", "Matière"],
  ["salle", "Salle"],
  ["seance", "Séance"],
];
function SessionContextEditor({ result, disabled, onSave }) {
  const [draft, setDraft] = useState(() =>
    Object.fromEntries(CONTEXT_FIELDS.map(([key]) => [key, result.options?.[key] || ""])),
  );
  return (
    <form
      className="context-editor"
      onSubmit={(e) => {
        e.preventDefault();
        onSave(draft);
      }}
    >
      <p className="hint">Informations imprimées en tête du rapport. Modifiables après l'analyse.</p>
      <div className="context-fields">
        {CONTEXT_FIELDS.map(([key, label]) => (
          <label key={key}>
            {label}
            <input
              value={draft[key]}
              maxLength={key === "seance" ? 120 : 80}
              placeholder={key === "seance" ? "ex. 08:00–12:00" : ""}
              onChange={(e) => setDraft({ ...draft, [key]: e.target.value })}
            />
          </label>
        ))}
      </div>
      <button className="btn ghost" type="submit" disabled={disabled}>
        Enregistrer les informations
      </button>
    </form>
  );
}
function AcousticPanels({ a }) {
  return (
    <div className="two-col">
      <section className="card">
        <h2>Forme d'onde</h2>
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
