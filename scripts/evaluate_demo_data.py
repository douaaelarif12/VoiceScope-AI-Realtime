"""Evaluate enrolled speakers on held-out local recordings; no accuracy claims on mixed audio."""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.acoustics import SR, read_wav
from services import speakers, vad

SUPPORTED_AUDIO = {".wav", ".flac", ".ogg"}


def audio_files(folder):
    return sorted(
        path for path in folder.glob("*")
        if path.is_file() and path.suffix.lower() in SUPPORTED_AUDIO
    )


def read_audio(path):
    return read_wav(path.read_bytes())


def load_dataset(root):
    profiles = {}
    samples = []
    counts = {}
    for folder in sorted(path for path in root.iterdir() if path.is_dir()):
        if folder.name.casefold() == "unknown":
            continue
        if folder.name.casefold() in ("inconnu", speakers.UNKNOWN.casefold()):
            raise ValueError(f"Rename the enrolled speaker folder '{folder.name}'; that label is reserved.")
        enrollment = audio_files(folder / "enroll")
        heldout = audio_files(folder / "heldout")
        if not enrollment or not heldout:
            raise ValueError(
                f"{folder.name}: add audio under enroll\\ and heldout\\."
            )
        vectors = []
        for path in enrollment:
            vectors.extend(speakers.embed_samples(read_audio(path)))
        if not vectors:
            raise ValueError(f"{folder.name}: enrollment audio produced no embeddings.")
        profiles[folder.name] = np.asarray(vectors, dtype=np.float32)
        counts[folder.name] = {"enrollment_files":len(enrollment),"heldout_files":len(heldout)}
        for path in heldout:
            samples.append({
                "truth":folder.name,
                "name":str(path.relative_to(root)),
                "wav":read_audio(path),
            })

    unknown_files = audio_files(root / "unknown" / "heldout")
    for path in unknown_files:
        samples.append({
            "truth":speakers.UNKNOWN,
            "name":str(path.relative_to(root)),
            "wav":read_audio(path),
        })
    if len(profiles) < 2:
        raise ValueError("Provide at least two speaker folders with enroll\\ and heldout\\ clips.")
    if not samples:
        raise ValueError("No held-out audio found under speaker folders or unknown\\heldout\\.")
    return profiles, samples, counts, len(unknown_files)


def get_scores(wav, profiles):
    result = speakers.identify(wav, profiles, threshold=0, margin=0)
    return result["scores"] or {}


def predict(scores, threshold):
    # Same rule as the application: no hidden tolerance or floor.
    return speakers.decision(scores, threshold, speakers.default_margin())[0]


def split_tune_test(samples):
    """Alternate held-out files per true label into tuning and test halves.

    Choosing the threshold and reporting accuracy on the same clips is
    optimistic; the report uses the test half only when both halves exist.
    """
    tune, test, seen = [], [], {}
    for sample in sorted(samples, key=lambda item: item["name"]):
        index = seen.get(sample["truth"], 0)
        (tune if index % 2 == 0 else test).append(sample)
        seen[sample["truth"]] = index + 1
    return tune, test


def summarize(samples, threshold, speaker_names, unknown_count):
    predictions = [
        {"truth":sample["truth"], "prediction":predict(sample["scores"], threshold)}
        for sample in samples
    ]
    labels = sorted(speaker_names, key=str.casefold)
    labels.append(speakers.UNKNOWN)
    matrix = {truth:{guess:0 for guess in labels} for truth in labels}
    for item in predictions:
        matrix.setdefault(item["truth"], {guess:0 for guess in labels})
        matrix[item["truth"]][item["prediction"]] += 1
    per_speaker = {}
    for name in sorted(set(item["truth"] for item in predictions), key=str.casefold):
        rows = [item for item in predictions if item["truth"] == name]
        correct = sum(item["prediction"] == name for item in rows)
        per_speaker[name] = {
            "correct":correct,
            "total":len(rows),
            "accuracy":round(correct/len(rows), 4) if rows else None,
        }
    correct = sum(item["truth"] == item["prediction"] for item in predictions)
    false_positives = sum(
        item["truth"] == speakers.UNKNOWN and item["prediction"] != speakers.UNKNOWN
        for item in predictions
    )
    return {
        "threshold":threshold,
        "accuracy":round(correct/len(predictions), 4),
        "correct":correct,
        "total":len(predictions),
        "unknown_false_positives":false_positives if unknown_count else None,
        "confusion_matrix":matrix,
        "accuracy_per_speaker":per_speaker,
        "predictions":predictions,
    }


def tune_threshold(samples, speaker_names, unknown_count):
    if not unknown_count:
        return None
    candidates = []
    for percent in range(40, 100):
        result = summarize(samples, percent/100, speaker_names, unknown_count)
        if result["unknown_false_positives"] == 0:
            candidates.append(result)
    if not candidates:
        return None
    return max(candidates, key=lambda item:(item["accuracy"], -item["threshold"]))


def mix_at_snr(signal, noise, snr_db):
    if not len(signal) or not len(noise):
        raise ValueError("Speech and room-noise clips must be non-empty.")
    if not np.isfinite(snr_db) or not -10 <= snr_db <= 80:
        raise ValueError("Noise SNR must be a finite value between -10 and 80 dB.")
    repeated = np.resize(np.asarray(noise, dtype=np.float32), len(signal))
    repeated = repeated - float(np.mean(repeated))
    signal_rms = float(np.sqrt(np.mean(np.square(signal, dtype=np.float64))))
    noise_rms = float(np.sqrt(np.mean(np.square(repeated, dtype=np.float64))))
    if signal_rms <= 1e-8 or noise_rms <= 1e-8:
        raise ValueError("Speech and room-noise samples must contain measurable audio.")
    target_noise_rms = signal_rms / (10 ** (snr_db/20))
    return np.clip(signal + repeated * (target_noise_rms/noise_rms), -1, 1).astype(np.float32)


def mixed_preview(path, profiles, threshold):
    if not path.exists():
        return {"available":False,"reason":"mixed.wav not found"}
    wav = read_audio(path)
    regions, method = vad.speech_regions(wav)
    rows = []
    for start, end in regions:
        first = int(start*SR)
        last = int(end*SR)
        for offset in range(first, last, 3*SR):
            clip = wav[offset:min(offset+3*SR, last)]
            if len(clip) < int(.5*SR):
                continue
            result = speakers.identify(clip, profiles, threshold, speakers.default_margin())
            rows.append({
                "start":round(offset/SR, 2),
                "end":round(min(offset+len(clip), last)/SR, 2),
                "speaker":result["locuteur"],
                "reason":result["raison"],
            })
    return {
        "available":True,
        "vad_method":method,
        "segments":rows,
        "accuracy":"not measured; mixed conversation has no speaker-time ground truth",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data/demo"))
    parser.add_argument("--noise-file", type=Path)
    parser.add_argument("--noise-snr-db", type=float, default=10.0)
    parser.add_argument("--output", type=Path, default=Path("tmp/demo-evaluation.json"))
    args = parser.parse_args()
    if not args.data.is_dir():
        raise SystemExit(
            f"Demo recordings not found: {args.data}. Add per-speaker enroll/heldout clips first."
        )

    profiles, raw_samples, counts, unknown_count = load_dataset(args.data)
    samples = [
        {**sample, "scores":get_scores(sample["wav"], profiles)}
        for sample in raw_samples
    ]
    tune_samples, test_samples = split_tune_test(samples)
    independent = bool(test_samples) and any(s["truth"] == "Inconnu" for s in tune_samples)
    if not independent:
        tune_samples = test_samples = samples
    default_threshold = speakers.default_threshold()
    default = summarize(test_samples, default_threshold, profiles, unknown_count)
    tuned = tune_threshold(tune_samples, profiles, unknown_count)
    selected_threshold = tuned["threshold"] if tuned else default_threshold
    selected = summarize(test_samples, selected_threshold, profiles, unknown_count) if tuned else default

    noise_file = args.noise_file or args.data/"room-noise.wav"
    noise_result = {"available":False,"reason":"record room-noise.wav to measure classroom-noise impact"}
    if noise_file.is_file():
        noise = read_audio(noise_file)
        noisy_samples = [
            {
                **sample,
                "scores":get_scores(mix_at_snr(sample["wav"], noise, args.noise_snr_db), profiles),
            }
            for sample in raw_samples
        ]
        noisy = summarize(noisy_samples, selected_threshold, profiles, unknown_count)
        noise_result = {
            "available":True,
            "noise_file":str(noise_file),
            "target_snr_db":args.noise_snr_db,
            "accuracy":noisy["accuracy"],
            "accuracy_change":round(noisy["accuracy"]-selected["accuracy"], 4),
            "unknown_false_positives":noisy["unknown_false_positives"],
            "accuracy_per_speaker":noisy["accuracy_per_speaker"],
        }

    report = {
        "data_root":str(args.data),
        "speakers":counts,
        "unknown_clips":unknown_count,
        "speaker_model":speakers.current_model(),
        "default_threshold":default_threshold,
        "default_margin":speakers.default_margin(),
        "tuned_threshold":selected_threshold if tuned else None,
        "independent_test_split":independent,
        "split_note":(
            "threshold tuned on half of the held-out clips, accuracy reported on the other half"
            if independent else
            "too few held-out clips to split: tuned and reported on the same clips (optimistic)"
        ),
        "tuning_note":(
            "selected by maximum tuning-half accuracy with zero unknown false positives"
            if tuned else
            "no threshold met the zero-false-positive constraint"
            if unknown_count else
            "not tuned: unknown\\heldout clips are required to enforce zero false positives"
        ),
        "selected_evaluation":selected,
        "default_evaluation":default,
        "room_noise":noise_result,
        "mixed_conversation":mixed_preview(args.data/"mixed.wav", profiles, selected_threshold),
        "limitations":[
            "The synthetic fallback sample is excluded from accuracy tuning.",
            "Mixed-conversation predictions are not accuracy without speaker-time ground truth.",
            "The configured SNR is not a calibrated classroom SPL measurement.",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        print(f"Demo evaluation failed: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
