"""Offline scoring of consented, independently annotated English interview takes."""
import argparse
import json
import math
import statistics
from collections import defaultdict
from pathlib import Path

from .speech import tokens


def word_errors(reference, hypothesis):
    previous = list(range(len(hypothesis) + 1))
    for i, expected in enumerate(reference, 1):
        current = [i]
        for j, actual in enumerate(hypothesis, 1):
            current.append(min(previous[j] + 1, current[-1] + 1, previous[j-1] + (expected != actual)))
        previous = current
    return previous[-1]


def event_matches(reference, predicted, gap):
    # Maximum one-to-one matching prevents nearby repetitions from double-counting.
    def distance(a, b):
        return max(abs(a["start"] - b["start"]), abs(a["end"] - b["end"]) if gap else 0)

    options = []
    for event in predicted:
        choices = [(distance(event, ref), j) for j, ref in enumerate(reference)
                   if (gap or tokens(event["text"]) == tokens(ref["text"])) and distance(event, ref) <= .250001]
        options.append([j for _, j in sorted(choices)])
    paired = {}

    def assign(i, visited):
        for j in options[i]:
            if j in visited:
                continue
            visited.add(j)
            if j not in paired or assign(paired[j], visited):
                paired[j] = i
                return True
        return False

    for i in sorted(range(len(options)), key=lambda k: len(options[k])):
        assign(i, set())
    errors = [abs(reference[j][edge] - predicted[i][edge]) * 1000 for j,i in paired.items() for edge in ("start","end")]
    return len(paired), errors


def ratio(a, b):
    return round(a / b, 4) if b else None


def summarize(rows):
    counts = {kind:[0,0,0] for kind in ("filler","gap")}
    errors, total, times = 0, 0, []
    name_total, name_missing = 0, 0
    for row in rows:
        ref = tokens(row["reference"]["transcript"])
        recognized = tokens(row["result"]["transcript"])
        errors += word_errors(ref, recognized)
        total += len(ref)
        for name in set(row["reference"].get("technical_names", [])):
            parts = tokens(name)
            if not parts:
                continue
            expected = sum(ref[i:i+len(parts)] == parts for i in range(len(ref)))
            found = sum(recognized[i:i+len(parts)] == parts for i in range(len(recognized)))
            name_total += expected
            name_missing += max(0, expected - found)
        for kind, count in counts.items():
            expected = [e for e in row["reference"]["events"] if e["kind"] == kind]
            predicted = [e for e in row["result"]["events"] if e["kind"] == kind]
            matched, offsets = event_matches(expected,predicted,kind=="gap")
            count[0] += matched
            count[1] += len(predicted)
            count[2] += len(expected)
            if kind == "gap":
                times.extend(offsets)
    scores = {}
    for kind, (matches, predicted, expected) in counts.items():
        scores[kind] = {"matched":matches, "predicted":predicted, "annotated":expected,
                        "precision":ratio(matches,predicted), "recall":ratio(matches,expected),
                        "f1":ratio(2*matches,predicted+expected)}
    scores["gap"]["median_boundary_error_ms"] = round(statistics.median(times),2) if times else None
    return {"takes":len(rows),"speakers":len({r["speaker"] for r in rows}),
            "minutes":round(sum(r["duration"] for r in rows)/60,2),"reference_words":total,
            "word_errors":errors,"wer":ratio(errors,total),"technical_name_mentions":name_total,
            "missing_technical_name_mentions":name_missing,**scores}


def evaluate(rows):
    speakers = {}
    for row in rows:
        if row["consented"] is not True or row["split"] not in ("tuning","holdout"):
            raise ValueError("Each row needs consent and a tuning or holdout split.")
        if speakers.setdefault(row["speaker"],row["split"]) != row["split"]:
            raise ValueError("Keep each speaker entirely in one split.")
    held = [r for r in rows if r["split"] == "holdout"]
    groups = defaultdict(list)
    latencies = defaultdict(list)
    for row in held:
        groups[row["condition"]].append(row)
        if row.get("latency_ms") is not None:
            latencies[str(round(row["duration"]))].append(row["latency_ms"])
    return {"corpus":summarize(rows), "holdout":summarize(held),
            "holdout_by_condition":{k:summarize(v) for k,v in groups.items()},
            "latency_by_duration_seconds":{k:{"takes":len(v),"median_ms":statistics.median(v),
                "p95_ms":sorted(v)[math.ceil(.95*len(v))-1]} for k,v in latencies.items()}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path, help="Private annotated JSON Lines file")
    args = parser.parse_args()
    rows = [json.loads(line) for line in args.manifest.read_text(encoding="utf-8").splitlines() if line.strip()]
    print(json.dumps(evaluate(rows), indent=2))
