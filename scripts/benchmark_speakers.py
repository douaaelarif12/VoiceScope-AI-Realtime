"""Compare speaker-embedding models with the application's exact decision rule.

Protocol (LibriSpeech dev-clean parquet from Hugging Face, 40 speakers):
  * every speaker: enrollment = first utterances until >= 15 s, cut into 3 s
    windows (like the app); test = later utterances cut into windows of
    ``--window`` seconds;
  * ``--trials`` random draws of 3 enrolled speakers; all other speakers act as
    unknown voices (open-set, like a classroom);
  * for each threshold, report how often a NAME is wrong (wrong person or an
    unknown voice named) and how often the right name is given.

This is read English speech recorded with good microphones: classroom audio
(reverberation, distance, children, French/Darija) will score lower.
"""
import argparse
import io
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services import speakers  # noqa: E402

SR = 16000


def load_corpus(path, max_utts):
    import pyarrow.parquet as pq
    rows = pq.read_table(path, columns=["audio", "speaker_id", "id"]).to_pylist()
    by_speaker = defaultdict(list)
    for row in sorted(rows, key=lambda r: r["id"]):
        if len(by_speaker[row["speaker_id"]]) >= max_utts:
            continue
        wav, rate = sf.read(io.BytesIO(row["audio"]["bytes"]), dtype="float32")
        if rate != SR:
            raise ValueError("LibriSpeech is expected at 16 kHz")
        by_speaker[row["speaker_id"]].append(wav)
    return by_speaker


def windows(wav, seconds):
    size = int(seconds * SR)
    return [wav[i:i + size] for i in range(0, len(wav) - size + 1, size)]


def split_speaker(utterances, window):
    enroll, used = [], 0
    for index, wav in enumerate(utterances):
        enroll.append(wav)
        used += len(wav)
        if used >= 15 * SR:
            break
    tests = [w for wav in utterances[index + 1:] for w in windows(wav, window)]
    return windows(np.concatenate(enroll), 3.0), tests


def embed_all(model, clips):
    return speakers.embed_batch(clips, model)


def evaluate(profiles, tests, thresholds, margin, trials, rng):
    names = sorted(profiles)
    stats = {t: {"known": 0, "right": 0, "wrong_person": 0, "unknown": 0, "unknown_named": 0} for t in thresholds}
    for _ in range(trials):
        enrolled = rng.sample(names, 3)
        templates = {n: profiles[n] for n in enrolled}
        for truth in names:
            for vector in tests[truth]:
                scores = speakers._profile_scores(vector, templates)
                for t in thresholds:
                    who, _ = speakers.decision(scores, t, margin)
                    s = stats[t]
                    if truth in enrolled:
                        s["known"] += 1
                        s["right"] += who == truth
                        s["wrong_person"] += who not in (truth, speakers.UNKNOWN)
                    else:
                        s["unknown"] += 1
                        s["unknown_named"] += who != speakers.UNKNOWN
    table = []
    for t in thresholds:
        s = stats[t]
        named = s["right"] + s["wrong_person"] + s["unknown_named"]
        wrong = s["wrong_person"] + s["unknown_named"]
        table.append({
            "threshold": round(t, 3),
            "correct_name_rate": s["right"] / s["known"],
            "wrong_person_rate": s["wrong_person"] / s["known"],
            "unknown_named_rate": s["unknown_named"] / s["unknown"],
            "wrong_among_named": wrong / named if named else 0.0,
        })
    return table


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("parquet", type=Path)
    parser.add_argument("--models", default="resemblyzer,ecapa")
    parser.add_argument("--window", type=float, default=3.0)
    parser.add_argument("--max-utts", type=int, default=25)
    parser.add_argument("--trials", type=int, default=60)
    parser.add_argument("--margin", type=float, default=0.05)
    parser.add_argument("--target-error", type=float, default=0.01)
    parser.add_argument("--output", type=Path, default=Path("tmp/speaker-benchmark.json"))
    args = parser.parse_args()

    corpus = load_corpus(args.parquet, args.max_utts)
    split = {spk: split_speaker(utts, args.window) for spk, utts in corpus.items()}
    report = {"speakers": len(split), "window_seconds": args.window, "margin": args.margin,
              "trials": args.trials, "models": {}}
    import time
    for model in args.models.split(","):
        started = time.perf_counter()
        cache = args.output.with_name(f"{args.output.stem}-{model}-w{args.window}.npz")
        if cache.exists():
            stored = np.load(cache, allow_pickle=True)
            profiles, tests = stored["profiles"].item(), stored["tests"].item()
        else:
            profiles, tests = {}, {}
            for spk, (enroll, test) in split.items():
                profiles[spk] = np.asarray(embed_all(model, enroll))
                tests[spk] = list(embed_all(model, test))
            cache.parent.mkdir(parents=True, exist_ok=True)
            np.savez(cache, profiles=np.array(profiles, dtype=object), tests=np.array(tests, dtype=object))
        print(f"{model}: embeddings in {time.perf_counter()-started:.0f} s, "
              f"{sum(len(v) for v in tests.values())} test windows", flush=True)
        thresholds = list(np.round(np.arange(0.20, 0.96, 0.01), 3))
        table = evaluate(profiles, tests, thresholds, args.margin, args.trials, random.Random(0))
        safe = [row for row in table if row["wrong_among_named"] <= args.target_error
                and row["unknown_named_rate"] <= args.target_error]
        best = max(safe, key=lambda r: r["correct_name_rate"]) if safe else None
        report["models"][model] = {"recommended": best, "table": table}
        line = (f"{model}: seuil {best['threshold']} -> nom correct {best['correct_name_rate']:.1%}, "
                f"mauvaise personne {best['wrong_person_rate']:.2%}, inconnu nommé {best['unknown_named_rate']:.2%}"
                if best else f"{model}: aucun seuil n'atteint {args.target_error:.0%} d'erreur")
        print(line, flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
