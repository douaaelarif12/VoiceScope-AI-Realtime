import { useEffect, useRef, useState } from "react";
import { waveformBars } from "./audio.js";
import { drawWave } from "./wave.js";

/** Player with the coloured wave of the whole recording; played part in full colour. */
export default function WavePlayer({ blob, url }) {
  const canvas = useRef(null);
  const player = useRef(null);
  const [levels, setLevels] = useState(null);

  useEffect(() => {
    let current = true;
    setLevels(null);
    (async () => {
      try {
        const decoder = new OfflineAudioContext(1, 1, 16000);
        const audio = await decoder.decodeAudioData(await blob.arrayBuffer());
        if (current) setLevels(waveformBars(audio.getChannelData(0), 220));
      } catch {
        // The player still works without the drawing.
      }
    })();
    return () => { current = false; };
  }, [blob]);

  useEffect(() => {
    if (!levels) return undefined;
    const audio = player.current;
    const scale = Math.max(...levels, 1e-6);
    let frame;
    const draw = () => {
      const started = audio.currentTime > 0 && audio.duration > 0;
      drawWave(canvas.current, levels, { scale, played: started ? audio.currentTime / audio.duration : 1 });
      if (!audio.paused && !audio.ended) frame = requestAnimationFrame(draw);
    };
    const redraw = () => {
      cancelAnimationFrame(frame);
      draw();
    };
    const events = ["play", "pause", "seeked", "ended"];
    events.forEach((name) => audio.addEventListener(name, redraw));
    const observer = new ResizeObserver(redraw);
    observer.observe(canvas.current);
    redraw();
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      events.forEach((name) => audio.removeEventListener(name, redraw));
    };
  }, [levels]);

  const seek = (event) => {
    const audio = player.current;
    if (!(audio.duration > 0)) return;
    const rect = event.currentTarget.getBoundingClientRect();
    audio.currentTime = ((event.clientX - rect.left) / rect.width) * audio.duration;
  };
  return (
    <div className="wave-player">
      {levels && <canvas ref={canvas} onClick={seek} role="img" aria-label="Onde vocale de l'enregistrement" />}
      <audio ref={player} controls src={url} />
    </div>
  );
}
