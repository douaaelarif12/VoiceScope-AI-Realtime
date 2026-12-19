import { useState } from "react";
import { FileDown, GitCompareArrows } from "lucide-react";
import { api } from "./api.js";

// One colour per session, reused in the table, the bars and the PDF.
const SERIES = ["#1E3A8A", "#C2410C", "#0F766E", "#8FB0EE", "#B45309", "#7C3AED", "#BE185D", "#4D7C0F", "#0E7490", "#57534E"];
const percent = (v) => `${Math.round(v)} %`;
const length = (s) => {
  const total = Math.round(s);
  return total >= 60 ? `${Math.floor(total / 60)} min ${String(total % 60).padStart(2, "0")} s` : `${total} s`;
};
const decimal = (v) => v.toFixed(1).replace(".", ",");

export default function Comparison({ history, busy, run, onAnalyse }) {
  const [chosen, setChosen] = useState([]);
  const [data, setData] = useState(null);
  // A deleted session must not stay selected.
  const ids = chosen.filter((id) => history.some((h) => h.id === id));
  const toggle = (id) => {
    setData(null);
    setChosen(ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id]);
  };
  if (history.length < 2) {
    return (
      <div className="empty">
        <GitCompareArrows size={40} />
        <h2>Il faut au moins deux séances.</h2>
        <p>
          {history.length
            ? "Une séance est déjà enregistrée. Analysez-en une deuxième pour les comparer."
            : "Analysez deux séances, puis revenez ici pour les comparer."}
        </p>
        <button className="btn primary" onClick={onAnalyse}>Analyser une séance</button>
      </div>
    );
  }
  return (
    <>
      <section className="card">
        <h2>Choisir les séances</h2>
        <p className="hint">Cochez au moins deux séances. Les 10 dernières analyses sont disponibles.</p>
        <div className="compare-list">
          {history.map((h) => (
            <label key={h.id} className={ids.includes(h.id) ? "chosen" : ""}>
              <input type="checkbox" checked={ids.includes(h.id)} disabled={busy} onChange={() => toggle(h.id)} />
              <span>
                <strong>{h.nom}</strong>
                <small>
                  Durée : {length(h.duree)}
                  {h.personnes.length > 0 && ` · ${h.personnes.join(", ")}`}
                </small>
              </span>
            </label>
          ))}
        </div>
        <div className="row">
          <button className="btn primary" disabled={busy || ids.length < 2} onClick={() => run(async () => setData(await api.comparer(ids)))}>
            <GitCompareArrows size={16} /> Comparer {ids.length > 1 ? `${ids.length} séances` : ""}
          </button>
          {data && (
            <button className="btn" disabled={busy} onClick={() => run(() => api.telechargerComparaison(ids))}>
              <FileDown size={16} /> Télécharger la comparaison (PDF)
            </button>
          )}
        </div>
      </section>
      {data && <Result data={data} />}
    </>
  );
}

function Result({ data }) {
  const { sessions, personnes, constats } = data;
  return (
    <>
      <section className="card">
        <h2>Ce qui change</h2>
        <ul className="compare-facts">
          {constats.map((line) => <li key={line}>{line}</li>)}
        </ul>
      </section>
      <section className="card">
        <h2>Les séances côte à côte</h2>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Séance</th><th>Durée</th><th>Parole</th><th>Personnes</th>
                <th>Plus de parole</th><th>Niveau moyen</th><th>Dépassements</th>
              </tr>
            </thead>
            <tbody>
              {sessions.map((s, i) => (
                <tr key={s.id}>
                  <td><i className="compare-key" style={{ background: SERIES[i] }} /><b>S{i + 1}</b> {s.nom}</td>
                  <td>{length(s.duree)}</td>
                  <td>{percent(s.parole_part)}</td>
                  <td>{s.personnes}</td>
                  <td>{s.plus_active || "—"}</td>
                  <td>{decimal(s.niveau_dbfs)} dBFS</td>
                  <td>{s.depassements}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="hint">
          Les niveaux sonores ne se comparent que si le micro, son réglage et sa
          position sont les mêmes.
        </p>
      </section>
      <section className="card">
        <h2>Participation par personne</h2>
        {!personnes.length && <p className="empty-text">Aucune parole détectée dans ces séances.</p>}
        {personnes.map((person) => (
          <div className="compare-person" key={person.nom}>
            <strong>{person.nom}</strong>
            <div>
              {person.valeurs.map((v, i) => (
                <div className="compare-bar" key={sessions[i].id}>
                  <b>S{i + 1}</b>
                  <span><i style={{ width: `${v ? v.participation : 0}%`, background: SERIES[i] }} /></span>
                  <small>{v ? `${percent(v.participation)} · ${length(v.secondes)}` : "ne parle pas"}</small>
                </div>
              ))}
            </div>
          </div>
        ))}
        <p className="hint">
          Pourcentage du temps de parole de chaque séance. Une même personne est
          suivie par son nom de profil.
        </p>
      </section>
    </>
  );
}
