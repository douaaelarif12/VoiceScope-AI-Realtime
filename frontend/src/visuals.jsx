import { useEffect, useRef, useState } from "react";
import {
  ResponsiveContainer,
  LineChart,
  Line,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
  BarChart,
  Bar,
  Cell,
} from "recharts";
const tooltip = {
  background: "#FFFFFF",
  border: "1px solid #D6D3CD",
  borderRadius: 10,
  color: "#1C1917",
};
export function SignalChart({ data, x, y, second, unit }) {
  return (
    <div className="plot" role="img" aria-label={`Graphique ${y} en ${unit}`}>
      <ResponsiveContainer width="100%" height={230}>
        <LineChart
          data={data}
          margin={{ left: 4, right: 15, top: 15, bottom: 10 }}
        >
          <CartesianGrid stroke="#E7E5E4" vertical={false} />
          <XAxis
            dataKey={x}
            type="number"
            domain={["dataMin", "dataMax"]}
            tickFormatter={(v) =>
              `${Math.round(v)}${x === "hz" ? " Hz" : " s"}`
            }
            minTickGap={55}
            stroke="#78716C"
          />
          <YAxis
            width={55}
            stroke="#78716C"
            tickFormatter={(v) => Number(v).toFixed(1)}
          />
          <Tooltip
            contentStyle={tooltip}
            labelFormatter={(v) =>
              `${Number(v).toFixed(2)} ${x === "hz" ? "Hz" : "s"}`
            }
            formatter={(v) => [`${Number(v).toFixed(3)} ${unit}`]}
          />
          <Line
            dataKey={y}
            stroke="#1E3A8A"
            dot={false}
            isAnimationActive={false}
            strokeWidth={1.5}
          />
          {second && (
            <Line
              dataKey={second}
              stroke="#8FB0EE"
              dot={false}
              isAnimationActive={false}
            />
          )}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
export function Participation({ data, label = "Temps de parole" }) {
  const sorted = [...data].sort((a, b) => b.secondes - a.secondes);
  return sorted.length ? (
    <div role="img" aria-label={`Graphique : ${label.toLowerCase()} par nom`}>
      <ResponsiveContainer width="100%" height={230}>
        <BarChart data={sorted}>
          <XAxis dataKey="nom" stroke="#78716C" interval={0} />
          <YAxis
            stroke="#78716C"
            tickFormatter={(value) => `${Number(value).toFixed(0)} s`}
          />
          <Tooltip
            contentStyle={tooltip}
            formatter={(value) => [`${Number(value).toFixed(1)} s`, label]}
          />
          <Bar dataKey="secondes" radius={[6, 6, 0, 0]}>
            {sorted.map((entry) => (
              <Cell
                key={entry.nom}
                fill={entry.nom === "Inconnue" ? "#A8A29E" : "#1E3A8A"}
              />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  ) : <p>Aucune parole détectée.</p>;
}
export function Categories({ events }) {
  const totals = {};
  events.forEach(
    (e) => (totals[e.categorie] = (totals[e.categorie] || 0) + e.fin - e.debut),
  );
  return events.length ? (
    <Participation
      data={Object.entries(totals).map(([nom, secondes]) => ({
        nom,
        secondes,
      }))}
      label="Durée sonore"
    />
  ) : (
    <p>Aucune catégorie sonore disponible.</p>
  );
}
export function Spectrogram({ data }) {
  const ref = useRef(null),
    [probe, setProbe] = useState(null);
  useEffect(() => {
    const canvas = ref.current,
      ctx = canvas.getContext("2d"),
      w = data.times.length,
      h = data.frequencies.length;
    canvas.width = w;
    canvas.height = h;
    const img = ctx.createImageData(w, h);
    for (let x = 0; x < w; x++)
      for (let y = 0; y < h; y++) {
        const v = Math.max(0, Math.min(1, (data.db[y][x] + 100) / 100)),
          i = ((h - 1 - y) * w + x) * 4;
        // Studio Tactile scale: ivory paper → navy → ink navy.
        const [r, g, bl] =
          v < 0.5
            ? [246 - 432 * v, 244 - 372 * v, 239 - 202 * v]
            : [30 - 40 * (v - 0.5), 58 - 80 * (v - 0.5), 138 - 180 * (v - 0.5)];
        img.data[i] = Math.round(r);
        img.data[i + 1] = Math.round(g);
        img.data[i + 2] = Math.round(bl);
        img.data[i + 3] = 255;
      }
    ctx.putImageData(img, 0, 0);
  }, [data]);
  const show = (e) => {
    const r = e.currentTarget.getBoundingClientRect(),
      x = Math.max(
        0,
        Math.min(
          data.times.length - 1,
          Math.floor(((e.clientX - r.left) / r.width) * data.times.length),
        ),
      ),
      y = Math.max(
        0,
        Math.min(
          data.frequencies.length - 1,
          Math.floor(
            (1 - (e.clientY - r.top) / r.height) * data.frequencies.length,
          ),
        ),
      );
    setProbe({ x, y });
  };
  return (
    <div>
      <div className="spectrogram">
        <span>
          <b>8 kHz</b>
          <b>4 kHz</b>
          <b>0 Hz</b>
        </span>
        <canvas
          ref={ref}
          role="img"
          aria-label="Spectrogramme temps-fréquence de 0 à 8 kHz"
          onPointerMove={show}
        />
      </div>
      <p className="hint">
        0 s → {data.times.at(-1)?.toFixed(2)} s · Survolez pour explorer
      </p>
      <label className="field">
        Colonne temporelle (clavier)
        <input
          type="range"
          min="0"
          max={data.times.length - 1}
          value={probe?.x || 0}
          onChange={(e) =>
            setProbe({ x: Number(e.target.value), y: probe?.y || 0 })
          }
        />
      </label>
      <label className="field">
        Bande de fréquence
        <input
          type="range"
          min="0"
          max={data.frequencies.length - 1}
          value={probe?.y || 0}
          onChange={(e) =>
            setProbe({ x: probe?.x || 0, y: Number(e.target.value) })
          }
        />
      </label>
      <output>
        {probe
          ? `${data.times[probe.x].toFixed(2)} s · ${data.frequencies[probe.y].toFixed(1)} Hz · ${data.db[probe.y][probe.x].toFixed(1)} dB`
          : "Sélectionnez un point du spectrogramme."}
      </output>
    </div>
  );
}
