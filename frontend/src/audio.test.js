import { describe, expect, it } from "vitest";
import {
  dominantFrequency,
  encodeWav,
  quietSplitIndex,
  rms,
  waveformBars,
} from "./audio.js";

describe("dominantFrequency", () => {
  it("returns the strongest bin inside 70 Hz – 4 kHz", () => {
    const spectrum = new Float32Array(1024).fill(-120);
    spectrum[100] = -20; // 100 * 48000 / 2048 ≈ 2343.75 Hz
    spectrum[2] = 0; // 47 Hz: below the voice band, ignored
    expect(dominantFrequency(spectrum, 48000, 2048)).toBeCloseTo(2343.75);
  });
  it("returns null for silence or invalid input", () => {
    expect(dominantFrequency(new Float32Array(1024).fill(-120), 48000, 2048)).toBeNull();
    expect(dominantFrequency([], 48000, 2048)).toBeNull();
    expect(dominantFrequency(new Float32Array(8), 0, 2048)).toBeNull();
  });
});

describe("waveformBars / rms", () => {
  it("computes one RMS value per bar", () => {
    const bars = waveformBars(new Float32Array([1, 1, 0, 0]), 2);
    expect(Array.from(bars)).toEqual([1, 0]);
    expect(rms(new Float32Array([0.5, -0.5]))).toBeCloseTo(0.5);
    expect(waveformBars(null).length).toBe(0);
  });
});

describe("encodeWav", () => {
  it("writes a mono 16-bit PCM header and clips samples", async () => {
    const blob = encodeWav(new Float32Array([0, 2, -2]), 16000);
    const view = new DataView(await blob.arrayBuffer());
    const text = (o) =>
      String.fromCharCode(...[0, 1, 2, 3].map((i) => view.getUint8(o + i)));
    expect(text(0)).toBe("RIFF");
    expect(text(8)).toBe("WAVE");
    expect(view.getUint16(22, true)).toBe(1);
    expect(view.getUint32(24, true)).toBe(16000);
    expect(view.getUint32(40, true)).toBe(6);
    expect(view.getInt16(46, true)).toBe(0x7fff);
    expect(view.getInt16(48, true)).toBe(-0x8000);
  });
});

describe("quietSplitIndex", () => {
  const chunk = (level) => new Float32Array(1000).fill(level);
  it("cuts after the quietest chunk of the last 1.5 s", () => {
    // 1000 samples per chunk at 1000 Hz = 1 s per chunk; 5 chunks = 5 s.
    const chunks = [chunk(0.5), chunk(0.5), chunk(0.5), chunk(0.01), chunk(0.5)];
    expect(quietSplitIndex(chunks, 0, 5, 1000, 3, 1.5)).toBe(4);
  });
  it("never sends less than the minimum duration", () => {
    const chunks = [chunk(0.0), chunk(0.5), chunk(0.5), chunk(0.5)];
    expect(quietSplitIndex(chunks, 0, 4, 1000, 3, 1.5)).toBe(3);
  });
  it("falls back to sending everything", () => {
    expect(quietSplitIndex([], 0, 0, 1000)).toBe(0);
    expect(quietSplitIndex([chunk(0.1)], 0, 1, 0)).toBe(1);
  });
});
