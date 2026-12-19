// Rainbow voice wave: mirrored fine bars with dots above the peaks.
// Every height comes from the real signal; only the dot spacing is decorative.
const STOPS = [
  [0, [38, 166, 154]], [0.14, [20, 120, 105]], [0.27, [150, 205, 60]], [0.36, [253, 224, 50]],
  [0.46, [255, 190, 20]], [0.53, [255, 120, 30]], [0.6, [239, 50, 50]], [0.68, [205, 35, 95]],
  [0.76, [95, 50, 110]], [0.86, [45, 65, 165]], [0.94, [130, 60, 185]], [1, [190, 60, 200]],
];

export function waveColor(position, alpha = 1) {
  const x = Math.max(0, Math.min(1, position));
  const next = Math.max(1, STOPS.findIndex(([at]) => at >= x));
  const [a, from] = STOPS[next - 1];
  const [b, to] = STOPS[next];
  const ratio = (x - a) / (b - a);
  return `rgba(${from.map((v, i) => Math.round(v + (to[i] - v) * ratio)).join(",")},${alpha})`;
}

// Stable pseudo-random value: a bar keeps its dots while it scrolls.
const noise = (n) => {
  const v = Math.sin(n * 127.1) * 43758.5453;
  return v - Math.floor(v);
};

/** Size the canvas for the screen; returns null while it is hidden. */
export function prepareCanvas(canvas) {
  const rect = canvas?.getBoundingClientRect();
  if (!rect?.width || !rect.height) return null;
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
  return { context, width, height };
}

/**
 * @param levels one level per bar, left to right
 * @param scale level drawn at full height
 * @param first sequence number of the first bar (live scrolling)
 * @param played 0..1: bars after this point are faded (playback)
 */
export function drawWave(canvas, levels, { scale, first = 0, played = 1 }) {
  const area = prepareCanvas(canvas);
  if (!area || !levels.length) return;
  const { context, width, height } = area;
  const count = levels.length;
  const step = width / count;
  const center = height / 2;
  const tallest = height * 0.3;
  const size = (i) => {
    const edge = Math.min(1, (Math.min(i, count - 1 - i) + 1) / (count * 0.05));
    return Math.max(0.8, Math.min(1, (levels[i] || 0) / scale) * tallest * edge);
  };
  for (let i = 0; i < count; i++) {
    const x = (i + 0.5) * step;
    const at = i / Math.max(1, count - 1);
    const strength = at <= played ? 1 : 0.22;
    const half = size(i);
    const id = first + i;
    // Soft halo, then the sharp line.
    context.fillStyle = waveColor(at, 0.3 * strength);
    context.fillRect(x - step * 0.75, center - half * 0.72, step * 1.5, half * 1.44);
    context.fillStyle = waveColor(at, strength);
    const line = Math.max(1, step * (0.28 + 0.4 * noise(id + 0.5)));
    context.fillRect(x - line / 2, center - half, line, half * 2);
    // Dots only above strong bars, so silence stays flat.
    const force = half / tallest;
    if (force < 0.32 || noise(id) < 0.72) continue;
    const reach = half + force * tallest * (0.25 + 0.4 * noise(id + 7));
    context.fillRect(x - 0.4, center - reach, 0.8, reach * 2);
    const dots = 2 + Math.floor(noise(id + 3) * 4);
    for (let d = 1; d <= dots; d++) {
      const y = half + ((reach - half) * d) / dots;
      const radius = 1 + 2.6 * noise(id * 3 + d) * force;
      context.beginPath();
      context.arc(x, center - y, radius, 0, Math.PI * 2);
      context.arc(x, center + y, radius, 0, Math.PI * 2);
      context.fill();
    }
  }
}
