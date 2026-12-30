"""Runs the samples through several OpenRouter models. This spends real credit.

    python -m scripts.compare_models [model ...]
"""
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from app import documents, intake

MODELS = ["google/gemini-3.8-flash", "anthropic/claude-haiku-5.5", "openai/gpt-6-luna"]
# reference: (insured value, missing details, conflicts, locations, claims)
EXPECTED = {
    "FR-1001": (18_400_000, ["Year built for 1200 Summit Road, Akron"], 0, 3, 1),
    "FR-1002": (7_900_000, [], 0, 2, 0),
    "FR-1003": (65_500_000, [], 1, 4, 2),
    "FR-1004": (None, ["Total insured value on the application", "Schedule of locations and values", "Claims history"], 0, 0, 0),
}


def trial(job):
    model, ref = job
    started = time.monotonic()
    try:
        r = intake.read_submission(documents.load(ref), model=model)
    except intake.IntakeError as exc:
        return model, ref, f"ERROR {exc}", 0, time.monotonic() - started
    got = (r["insured_value"], r["missing"], len(r["conflicts"]), len(r["facts"]["locations"]), len(r["facts"]["claims"]))
    notes = [] if got == EXPECTED[ref] else [f"expected {EXPECTED[ref]}, got {got}"]
    notes += [f"{k}: {v}" for k, v in r["problems"].items()]
    if r["attempts"] > 1:
        notes.append("needed a second attempt")
    return model, ref, "; ".join(notes) or "all correct", r["cost_usd"], time.monotonic() - started


if __name__ == "__main__":
    jobs = [(m, ref) for m in (sys.argv[1:] or MODELS) for ref in EXPECTED]
    with ThreadPoolExecutor(4) as pool:
        for model, ref, note, cost, seconds in pool.map(trial, jobs):
            print(f"{model:30} {ref} ${cost:.4f} {seconds:5.1f}s  {note}", flush=True)
