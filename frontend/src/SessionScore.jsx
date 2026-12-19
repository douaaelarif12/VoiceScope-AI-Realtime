// "Partition de la séance": one staff line per voice, one bar per 250 ms of
// speech attributed to that voice, bar height = digital level (dBFS).
// Built only from the analysis result: niveaux (levels) + segments (speakers).
const UNKNOWN = new Set(["Inconnue", "Inconnu"]);
const INK = ["#1E3A8A", "#3B6FD8", "#8FB0EE", "#0E7490", "#4F46E5", "#155E75", "#6366F1", "#0369A1"];
const STONE = "#A8A29E";
const FLOOR = -60;

const fmt = (s) =>
  `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

export function scoreRows(result) {
  const totals = new Map();
  for (const s of result.segments || []) {
    totals.set(s.locuteur, (totals.get(s.locuteur) || 0) + (s.fin - s.debut));
  }
  const named = [...totals.keys()].filter((n) => !UNKNOWN.has(n));
  named.sort((a, b) => totals.get(b) - totals.get(a));
  const unknown = [...totals.keys()].filter((n) => UNKNOWN.has(n));
  return [...named, ...unknown].map((name, i) => ({
    name,
    seconds: totals.get(name),
    color: UNKNOWN.has(name) ? STONE : INK[i % INK.length],
    unknown: UNKNOWN.has(name),
  }));
}

export default function SessionScore({ result }) {
  const rows = scoreRows(result);
  const duration = Math.max(result.duree || 0, 0.001);
  const W = 1000;
  const rowH = 56;
  const H = Math.max(rows.length, 1) * rowH;
  const levels = result.niveaux || [];
  const step = levels.length > 1 ? levels[1].t - levels[0].t : 0.25;
  const barW = Math.max(1, (step / duration) * W * 0.62);
  const ticks = Array.from({ length: 5 }, (_, i) => (duration * i) / 4);

  // Speaker of each level frame, from the speaker windows (VAD regions).
  const whoAt = (t) =>
    (result.segments || []).find((s) => t >= s.debut && t < s.fin)?.locuteur;

  const bars = [];
  levels.forEach((frame, i) => {
    const who = whoAt(frame.t + step / 2);
    const row = rows.findIndex((r) => r.name === who);
    if (row < 0) return;
    const v = Math.max(0, Math.min(1, (frame.dbfs - FLOOR) / -FLOOR));
    const h = Math.max(3, v * (rowH - 14));
    bars.push(
      <rect
        key={i}
        x={(frame.t / duration) * W}
        y={row * rowH + rowH / 2 - h / 2}
        width={barW}
        height={h}
        rx={Math.min(barW / 2, 1.5)}
        fill={rows[row].color}
        style={{ "--d": `${Math.round((frame.t / duration) * 900)}ms` }}
      />,
    );
  });

  if (!rows.length) {
    return (
      <p className="hint">
        Aucune parole détectée dans cette séance : la partition est vide.
      </p>
    );
  }
  return (
    <figure className="score">
      <div className="score-names">
        {rows.map((r) => (
          <div key={r.name} style={{ height: rowH }}>
            <i style={{ background: r.color }} />
            <span className={r.unknown ? "unknown-speaker" : ""}>{r.name}</span>
            <time>{fmt(r.seconds)}</time>
          </div>
        ))}
      </div>
      <div className="score-staff">
        <svg
          viewBox={`0 0 ${W} ${H}`}
          preserveAspectRatio="none"
          style={{ height: H }}
          role="img"
          aria-label={`Partition de la séance : ${rows
            .map((r) => `${r.name} ${Math.round(r.seconds)} s`)
            .join(", ")}`}
        >
          {rows.map((r, i) => (
            <line
              key={r.name}
              x1="0"
              x2={W}
              y1={i * rowH + rowH / 2}
              y2={i * rowH + rowH / 2}
              className="score-line"
            />
          ))}
          <g className="score-bars">{bars}</g>
        </svg>
        <div className="score-axis">
          {ticks.map((t) => (
            <time key={t}>{fmt(t)}</time>
          ))}
        </div>
      </div>
      <figcaption className="hint">
        Chaque barre représente 250 ms de parole attribuée à une voix ; sa
        hauteur suit le niveau numérique (dBFS). « Inconnue » regroupe les voix
        qui n'ont pas pu être identifiées avec certitude.
      </figcaption>
    </figure>
  );
}
