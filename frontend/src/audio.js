const RATE = 16000;

export function dominantFrequency(
  spectrum,
  sampleRate,
  fftSize,
  minHz = 70,
  maxHz = 4000,
) {
  if (!spectrum?.length || !Number.isFinite(sampleRate) || sampleRate <= 0) {
    return null;
  }
  const first = Math.max(1, Math.ceil((minHz * fftSize) / sampleRate));
  const last = Math.min(
    spectrum.length - 1,
    Math.floor((maxHz * fftSize) / sampleRate),
  );
  let bestIndex = -1;
  let bestDb = -Infinity;
  for (let index = first; index <= last; index++) {
    if (spectrum[index] > bestDb) {
      bestDb = spectrum[index];
      bestIndex = index;
    }
  }
  return bestIndex >= 0 && Number.isFinite(bestDb) && bestDb > -100
    ? (bestIndex * sampleRate) / fftSize
    : null;
}

export function waveformBars(samples, count = 88) {
  if (!samples?.length || !Number.isInteger(count) || count <= 0) {
    return new Float32Array(0);
  }
  const bars = new Float32Array(count);
  for (let index = 0; index < count; index++) {
    const start = Math.floor((index * samples.length) / count);
    const end = Math.max(
      start + 1,
      Math.floor(((index + 1) * samples.length) / count),
    );
    let sum = 0;
    for (let sample = start; sample < end && sample < samples.length; sample++) {
      sum += samples[sample] * samples[sample];
    }
    bars[index] = Math.sqrt(sum / Math.max(1, end - start));
  }
  return bars;
}

export function rms(samples) {
  if (!samples?.length) return 0;
  let sum = 0;
  for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
  return Math.sqrt(sum / samples.length);
}

/**
 * Choose where to cut a live block so words are not split in half.
 * Returns an exclusive chunk index in (start, end]: the quietest chunk among
 * those ending in the last `searchSeconds`, once at least `minSeconds` of
 * audio are included. Falls back to `end` (send everything).
 */
export function quietSplitIndex(
  chunks,
  start,
  end,
  sampleRate,
  minSeconds = 3,
  searchSeconds = 1.5,
) {
  if (!chunks?.length || end <= start || !(sampleRate > 0)) return end;
  let total = 0;
  const cumulative = [];
  for (let i = start; i < end; i++) {
    total += chunks[i].length;
    cumulative.push(total);
  }
  let best = end;
  let bestLevel = Infinity;
  for (let i = start; i < end; i++) {
    const upTo = cumulative[i - start] / sampleRate;
    if (upTo < minSeconds || total / sampleRate - upTo > searchSeconds) continue;
    const level = rms(chunks[i]);
    if (level < bestLevel) {
      bestLevel = level;
      best = i + 1;
    }
  }
  return best;
}

/**
 * Live phrase held in chunks[start..end). `cut` is the index where it ends:
 * the first short pause after some speech, or a quiet moment when it gets too
 * long. null = still being spoken. Using the first pause keeps two people in
 * separate phrases even when recognition is late.
 */
export function livePhrase(chunks, start, end, sampleRate, { pause = 0.4, minimum = 0.9, maximum = 7 } = {}) {
  let total = 0;
  let loudest = 0;
  let quietFor = 0;
  let spoken = false;
  for (let i = start; i < end && sampleRate > 0; i++) {
    const level = rms(chunks[i]);
    const seconds = chunks[i].length / sampleRate;
    total += seconds;
    loudest = Math.max(loudest, level);
    spoken = spoken || level > 0.01;
    // Quiet = well below the loudest moment of this phrase.
    quietFor = level < Math.max(0.006, loudest * 0.12) ? quietFor + seconds : 0;
    if (!spoken && total >= 1) return { cut: i + 1, spoken, seconds: total };
    if (spoken && quietFor >= pause && total >= minimum) return { cut: i + 1, spoken, seconds: total };
    if (spoken && total >= maximum) {
      return { cut: quietSplitIndex(chunks, start, i + 1, sampleRate, 3, 2), spoken, seconds: total };
    }
  }
  return { cut: null, spoken, seconds: total };
}

export function encodeWav(samples, rate = RATE) {
  const buf = new ArrayBuffer(44 + samples.length * 2);
  const v = new DataView(buf);
  const w = (o, s) => {
    for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i));
  };
  w(0, "RIFF");
  v.setUint32(4, 36 + samples.length * 2, true);
  w(8, "WAVE");
  w(12, "fmt ");
  v.setUint32(16, 16, true);
  v.setUint16(20, 1, true);
  v.setUint16(22, 1, true);
  v.setUint32(24, rate, true);
  v.setUint32(28, rate * 2, true);
  v.setUint16(32, 2, true);
  v.setUint16(34, 16, true);
  w(36, "data");
  v.setUint32(40, samples.length * 2, true);
  let o = 44;
  for (let i = 0; i < samples.length; i++, o += 2) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    v.setInt16(o, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return new Blob([buf], { type: "audio/wav" });
}

export async function samplesToWav16k(samples, sourceRate) {
  if (!samples.length || !Number.isFinite(sourceRate) || sourceRate <= 0) {
    throw new Error("Aucun audio exploitable.");
  }
  if (samples.length / sourceRate > 300) {
    throw new Error("Durée limitée à 5 minutes.");
  }
  const Offline = window.OfflineAudioContext || window.webkitOfflineAudioContext;
  if (!Offline) throw new Error("Conversion audio indisponible dans ce navigateur.");
  const length = Math.max(Math.ceil((samples.length * RATE) / sourceRate), 1);
  const off = new Offline(1, length, RATE);
  const buffer = off.createBuffer(1, samples.length, sourceRate);
  buffer.getChannelData(0).set(samples);
  const src = off.createBufferSource();
  src.buffer = buffer;
  src.connect(off.destination);
  src.start();
  const rendered = await off.startRendering();
  return encodeWav(rendered.getChannelData(0), RATE);
}

/** Décode n'importe quel audio du navigateur (webm, mp3, wav, m4a...) en WAV mono 16 kHz. */
export async function toWav16k(blob) {
  if (blob.size > 32 * 1024 * 1024) throw new Error("Fichier limité à 32 Mio.");
  const data = await blob.arrayBuffer();
  const Ctx = window.AudioContext || window.webkitAudioContext;
  const ctx = new Ctx();
  let decoded;
  try {
    decoded = await ctx.decodeAudioData(data.slice(0));
  } finally {
    ctx.close();
  }
  if (decoded.duration > 300) throw new Error("Durée limitée à 5 minutes.");
  const Offline = window.OfflineAudioContext || window.webkitOfflineAudioContext;
  if (!Offline) throw new Error("Conversion audio indisponible dans ce navigateur.");
  const length = Math.max(Math.ceil(decoded.duration * RATE), 1);
  const off = new Offline(1, length, RATE);
  const src = off.createBufferSource();
  src.buffer = decoded;
  src.connect(off.destination);
  src.start();
  const rendered = await off.startRendering();
  return encodeWav(rendered.getChannelData(0), RATE);
}
