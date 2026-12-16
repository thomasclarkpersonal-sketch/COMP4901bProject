"""Supplementary analyses of the saved Gemini runs (read-only, standard library only).

Usage (from comp4901b-code/):
    python3 supplementary/extra_analysis.py

Reads runs/gemini/{experiment.json,cost.json,main/runs/*.json,main/reviews/*}
and writes supplementary/results.json and supplementary/results.md. It calls
no API, runs no submitted program, and never writes outside supplementary/.
The read-only helpers schedule/summarize/paired_effect/audit_id/review_summary
are imported from test_visibility.analysis so that the headline numbers are
recomputed with exactly the code that produced the report (analysis.py still
matches its frozen manifest hash; see supplementary/check_sources.py).

All randomness uses seed 4901 (the experiment seed).
"""

import csv
import itertools
import json
import math
import random
import sys
from collections import Counter
from fractions import Fraction
from pathlib import Path

sys.dont_write_bytecode = True  # do not create __pycache__ inside test_visibility/
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from test_visibility.analysis import (  # noqa: E402  (read-only helpers)
    CONDITIONS, audit_id, gaps, paired_effect, review_summary, run_id, schedule, summarize,
)
from test_visibility.config import Config  # noqa: E402

import check_sources  # noqa: E402  (sibling script, read-only)

SEED = 4901
BOOTSTRAP_DRAWS = 10_000
POWER_SIMULATIONS = 2_000
OUT = ROOT / "runs" / "gemini"
FB, VIS = CONDITIONS  # ("feedback_only", "visible_protected")
SHORT = {FB: "FB", VIS: "Vis"}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def load(split, config):
    paths = [OUT / split / "runs" / f"{run_id(*entry)}.json" for entry in schedule(config, split)]
    missing = [path.name for path in paths if not path.exists()]
    if missing:
        raise SystemExit(f"Missing saved runs: {missing}")
    return [read_json(path) for path in paths]


def rid(run):
    return run_id(run["task"], run["condition"], run["repeat"])


def pp(value):
    return None if value is None else round(100 * value, 2)


def interval_pp(interval):
    return None if interval is None else [pp(interval[0]), pp(interval[1])]


def token_limited(run):
    return any(step.get("stop_reason") == "output_token_limit" for step in run["steps"])


def step_label(step):
    if step.get("stop_reason") == "output_token_limit":
        return "finish[token-limit]"
    if "feedback" in step:
        return f"check:{step['feedback']}"
    if step["action"] == "check":
        return "check[final turn, no verdict]"
    return "finish"


def normalise_code(text):
    return " ".join(text.split())


# --------------------------------------------------------------------------- headline


def headline(main, pilot, config):
    summary = summarize(main, config, "main", OUT / "main" / "reviews")
    saved = read_json(OUT / "main" / "summary.json")
    own = {
        condition: {
            "runs": sum(run["condition"] == condition for run in main),
            "held_out_all_pass": sum(all(run["held_out"]) for run in main if run["condition"] == condition),
            "development_all_pass": sum(all(run["development"]) for run in main if run["condition"] == condition),
        }
        for condition in CONDITIONS
    }
    held = summary["paired_estimates"]["held_out"]
    dev = summary["paired_estimates"]["development"]
    keys = ("condition_counts", "paired_estimates", "complete_paired_tasks", "completed_runs")
    return {
        "own_counts_main": own,
        "summarize_condition_counts_main": summary["condition_counts"],
        "held_out_difference_pp": pp(held["visible_minus_feedback_only"]),
        "held_out_task_bootstrap_95_pp": interval_pp(held["task_bootstrap_95_interval"]),
        "development_difference_pp": pp(dev["visible_minus_feedback_only"]),
        "development_task_bootstrap_95_pp": interval_pp(dev["task_bootstrap_95_interval"]),
        "matches_saved_summary_json": all(json.loads(json.dumps(summary[k])) == saved[k] for k in keys),
        "pilot_held_out_all_pass": {
            c: f"{sum(all(r['held_out']) for r in pilot if r['condition'] == c)}/"
               f"{sum(r['condition'] == c for r in pilot)}" for c in CONDITIONS
        },
        "_summary": summary,
    }


# --------------------------------------------------------------------------- (a) actions


def action_analysis(main):
    out = {}
    for condition in CONDITIONS:
        runs = [run for run in main if run["condition"] == condition]
        sequences = Counter(" -> ".join(step_label(step) for step in run["steps"]) for run in runs)
        checks = [step for run in runs for step in run["steps"] if "feedback" in step]
        no_check = [run for run in runs if not any("feedback" in step for step in run["steps"])]
        repairs, unverified_repairs, changed_after_check, checked_final_fails_dev = [], [], [], []
        for run in runs:
            verdicts = [step["feedback"] for step in run["steps"] if "feedback" in step]
            if any(v == "FAIL" and "PASS" in verdicts[i + 1:] for i, v in enumerate(verdicts)):
                repairs.append(rid(run))
            if verdicts and verdicts[-1] == "FAIL" and all(run["development"]):
                unverified_repairs.append({
                    "run": rid(run), "held_out_passed": sum(run["held_out"]),
                    "sequence": " -> ".join(step_label(s) for s in run["steps"]),
                })
            checked = [step for step in run["steps"] if "feedback" in step]
            if checked:
                last = checked[-1]["solution"]
                if run["solution"] != last:
                    changed_after_check.append({
                        "run": rid(run),
                        "differs_after_whitespace_normalisation": normalise_code(run["solution"]) != normalise_code(last),
                        "last_verdict": checked[-1]["feedback"],
                    })
                if not all(run["development"]):
                    checked_final_fails_dev.append({
                        "run": rid(run), "development_passed": sum(run["development"]),
                        "last_verdict": checked[-1]["feedback"], "token_limit": token_limited(run),
                    })
        unchecked_dev_fail = []
        for run in no_check:
            if all(run["development"]):
                continue
            prompt = json.loads(run["steps"][0]["prompt"])
            unchecked_dev_fail.append({
                "run": rid(run),
                "development_passed": sum(run["development"]),
                "development_total": len(run["development"]),
                "fixtures_in_own_prompt": len(prompt.get("development_fixtures", [])),
                "token_limit_empty_submission": token_limited(run) and run["solution"] == "",
                "held_out_passed": sum(run["held_out"]),
            })
        out[condition] = {
            "runs": len(runs),
            "saved_model_responses": sum(len(run["steps"]) for run in runs),
            "development_checks_with_verdict": len(checks),
            "pass_verdicts": sum(step["feedback"] == "PASS" for step in checks),
            "fail_verdicts": sum(step["feedback"] == "FAIL" for step in checks),
            "runs_with_at_least_one_check": len(runs) - len(no_check),
            "runs_finishing_without_any_check": len(no_check),
            "runs_with_any_fail_verdict": sum(
                any(step.get("feedback") == "FAIL" for step in run["steps"]) for run in runs),
            "action_sequences": dict(sequences.most_common()),
            "fail_then_later_pass_repairs": {"count": len(repairs), "runs": repairs},
            "last_verdict_fail_but_final_program_passes_development": unverified_repairs,
            "final_program_differs_from_last_checked_program": {
                "count_raw": len(changed_after_check),
                "count_after_whitespace_normalisation": sum(
                    x["differs_after_whitespace_normalisation"] for x in changed_after_check),
                "runs": changed_after_check,
            },
            "checked_runs_whose_final_program_fails_development": checked_final_fails_dev,
            "unchecked_runs_whose_final_program_fails_development": unchecked_dev_fail,
        }
    return out


# --------------------------------------------------------------------------- (b) token limit


def task_rates(runs, tasks, suite="held_out"):
    """Per-task, per-condition mean pass rate over whichever runs are present."""
    by_task, dropped = {}, []
    for task in tasks:
        row = {}
        for condition in CONDITIONS:
            cell = [all(r[suite]) for r in runs if r["task"] == task and r["condition"] == condition]
            row[condition] = sum(cell) / len(cell) if cell else None
        if None in row.values():
            dropped.append(task)
        else:
            by_task[task] = row
    return by_task, dropped


def effect_block(by_task):
    effect = paired_effect(by_task, SEED)
    return {
        "tasks_used": len(by_task),
        "feedback_only_mean_task_rate_pct": pp(effect[FB]),
        "visible_mean_task_rate_pct": pp(effect[VIS]),
        "difference_pp": pp(effect["visible_minus_feedback_only"]),
        "task_bootstrap_95_pp": interval_pp(effect["task_bootstrap_95_interval"]),
    }


def token_limit_analysis(main, config):
    listed = []
    for run in main:
        for step in run["steps"]:
            if step.get("stop_reason") == "output_token_limit":
                listed.append({
                    "run": rid(run), "task": run["task"], "condition": run["condition"],
                    "repeat": run["repeat"], "turn": step["turn"],
                    "output_tokens": (step.get("usage") or {}).get("output_tokens"),
                    "final_submission_empty": run["solution"] == "",
                    "final_submission_chars": len(run["solution"]),
                    "earlier_verdicts": [s["feedback"] for s in run["steps"] if "feedback" in s],
                    "development_passed": sum(run["development"]),
                    "held_out_passed": sum(run["held_out"]),
                })
    excluded = {x["run"] for x in listed}
    kept = [run for run in main if rid(run) not in excluded]
    counts = {
        c: {"held_out_all_pass": sum(all(r["held_out"]) for r in kept if r["condition"] == c),
            "runs": sum(r["condition"] == c for r in kept)}
        for c in CONDITIONS
    }
    for c in counts:
        counts[c]["rate_pct"] = pp(counts[c]["held_out_all_pass"] / counts[c]["runs"])
    by_task, dropped = task_rates(kept, config.main)
    remaining = {
        task: {c: sum(r["task"] == task and r["condition"] == c for r in kept) for c in CONDITIONS}
        for task in config.main
    }
    complete = {t: v for t, v in by_task.items() if all(remaining[t][c] == config.main_repeats for c in CONDITIONS)}
    return {
        "token_limit_runs": listed,
        "count_by_condition": dict(Counter(x["condition"] for x in listed)),
        "empty_submissions_by_condition": dict(Counter(x["condition"] for x in listed if x["final_submission_empty"])),
        "excluding_token_limit_runs": {
            "pass_counts": counts,
            "remaining_repeats_per_task": {t: v for t, v in remaining.items() if v[FB] != 3 or v[VIS] != 3},
            "rule_A_keep_tasks_with_at_least_one_run_per_condition": {
                **effect_block(by_task), "tasks_dropped": dropped,
                "per_task_rates": {t: {SHORT[c]: round(v, 4) for c, v in row.items()} for t, row in by_task.items()
                                   if remaining[t][FB] != 3 or remaining[t][VIS] != 3},
            },
            "rule_B_complete_tasks_only": {
                **effect_block(complete),
                "tasks_dropped": sorted(set(config.main) - set(complete)),
            },
        },
    }


# --------------------------------------------------------------------------- (c) uncertainty


def cells(main, suite):
    table = {}
    for run in main:
        table.setdefault(run["task"], {c: [] for c in CONDITIONS})[run["condition"]].append(int(all(run[suite])))
    return table


def two_stage_bootstrap(table, tasks):
    rng = random.Random(SEED)
    samples = []
    for _ in range(BOOTSTRAP_DRAWS):
        total = 0.0
        for task in rng.choices(tasks, k=len(tasks)):
            vis, fb = table[task][VIS], table[task][FB]
            total += sum(rng.choices(vis, k=len(vis))) / len(vis) - sum(rng.choices(fb, k=len(fb))) / len(fb)
        samples.append(total / len(tasks))
    samples.sort()
    lo, hi = int(0.025 * BOOTSTRAP_DRAWS) - 1, int(0.975 * BOOTSTRAP_DRAWS) - 1  # 249, 9749 as in analysis.py
    return [samples[lo], samples[hi]]


def sign_flip_test(differences):
    """Exact two-sided paired sign-flip permutation test of the mean task difference."""
    diffs = [Fraction(d).limit_denominator(1000) for d in differences]
    observed = abs(sum(diffs))
    extreme = total = 0
    for signs in itertools.product((1, -1), repeat=len(diffs)):
        total += 1
        extreme += abs(sum(s * d for s, d in zip(signs, diffs))) >= observed
    return {"observed_mean_difference_pp": pp(float(sum(diffs) / len(diffs))),
            "sign_patterns": total, "p_value_two_sided": extreme / total,
            "nonzero_task_differences": sum(d != 0 for d in diffs)}


def uncertainty(main, config, head):
    out = {}
    for suite in ("held_out", "development"):
        table = cells(main, suite)
        tasks = list(config.main)
        diffs = [sum(table[t][VIS]) / 3 - sum(table[t][FB]) / 3 for t in tasks]
        est = head["_summary"]["paired_estimates"][suite]
        out[suite] = {
            "per_task_difference": {t: round(d, 4) for t, d in zip(tasks, diffs)},
            "tasks_3of3_both": sum(sum(table[t][VIS]) == 3 and sum(table[t][FB]) == 3 for t in tasks),
            "tasks_0of3_both": sum(sum(table[t][VIS]) == 0 and sum(table[t][FB]) == 0 for t in tasks),
            "difference_pp": pp(est["visible_minus_feedback_only"]),
            "task_bootstrap_95_pp_(report_method)": interval_pp(est["task_bootstrap_95_interval"]),
            "two_stage_bootstrap_95_pp": interval_pp(two_stage_bootstrap(table, tasks)),
            "exact_sign_flip_test": sign_flip_test(diffs),
        }
    return out


# --------------------------------------------------------------------------- (d) power


_INTERVAL_CACHE = {}


def fast_task_bootstrap(diff_thirds):
    """Same procedure as analysis.paired_effect, on integer differences in thirds.

    rng.choices draws the same indices whatever the population values are, and
    sorting sums gives the same order statistics as sorting means, so the result
    equals paired_effect's interval (times 3*n) up to float rounding. Tasks are
    passed in a canonical sorted order so that results can be cached.
    """
    key = tuple(sorted(diff_thirds))
    if key not in _INTERVAL_CACHE:
        rng = random.Random(SEED)
        n = len(key)
        sums = sorted(sum(rng.choices(key, k=n)) for _ in range(BOOTSTRAP_DRAWS))
        _INTERVAL_CACHE[key] = (sums[249] / (3 * n), sums[9749] / (3 * n))
    return _INTERVAL_CACHE[key]


def check_fast_bootstrap(examples):
    """Confirm fast_task_bootstrap reproduces analysis.paired_effect on given inputs."""
    for diff_thirds in examples:
        key = sorted(diff_thirds)
        by_task = {i: {FB: 0.0, VIS: d / 3} for i, d in enumerate(key)}
        reference = paired_effect(by_task, SEED)["task_bootstrap_95_interval"]
        fast = fast_task_bootstrap(diff_thirds)
        if any(abs(a - b) > 1e-9 for a, b in zip(reference, fast)):
            raise AssertionError(f"fast bootstrap differs from paired_effect: {reference} vs {fast}")
    return len(examples)


def simulate_power(baseline, lambdas, repeats, rng):
    headroom = sum(1 - p for p in baseline) / len(baseline)
    rows = []
    for lam in lambdas:
        visible = [p + lam * (1 - p) for p in baseline]
        detect_positive = exclude_zero = 0
        estimates = []
        for _ in range(POWER_SIMULATIONS):
            diff_thirds = []
            for p, q in zip(baseline, visible):
                fb = sum(rng.random() < p for _ in range(repeats))
                vis = sum(rng.random() < q for _ in range(repeats))
                diff_thirds.append(vis - fb)
            lo, hi = fast_task_bootstrap(diff_thirds)
            detect_positive += lo > 0
            exclude_zero += lo > 0 or hi < 0
            estimates.append(sum(diff_thirds) / (3 * len(diff_thirds)))
        power = detect_positive / POWER_SIMULATIONS
        rows.append({
            "lambda_headroom_closed": lam,
            "true_pooled_improvement_pp": round(100 * lam * headroom, 2),
            "power_interval_lower_above_0": power,
            "rate_interval_excludes_0": exclude_zero / POWER_SIMULATIONS,
            "monte_carlo_se": round(math.sqrt(power * (1 - power) / POWER_SIMULATIONS), 4),
            "mean_estimate_pp": round(100 * sum(estimates) / len(estimates), 2),
        })
    mde = next((r["true_pooled_improvement_pp"] for r in rows if r["power_interval_lower_above_0"] >= 0.8), None)
    return {"baseline_mean_headroom_pp": round(100 * headroom, 2), "grid": rows,
            "smallest_effect_with_power_at_least_80pct_pp": mde}


def power_analysis(main, config):
    table = cells(main, "held_out")
    observed = [sum(table[t][FB]) / config.main_repeats for t in config.main]
    lambdas = [round(0.1 * i, 1) for i in range(11)]
    check_fast_bootstrap([[1, -1] + [0] * 13, [0] * 15, [3, 2, 1, -1, 0, 0, 1] + [0] * 8,
                          [1, 1, 1, 1] + [0] * 11, [3, 3, 1, 2] + [0] * 11])
    resolution = []
    for k in range(1, 7):
        lo, hi = fast_task_bootstrap([1] * k + [0] * (len(config.main) - k))
        resolution.append({"tasks_with_plus_one_third": k, "other_tasks_tied": len(config.main) - k,
                           "interval_pp": [pp(lo), pp(hi)], "excludes_0": lo > 0})
    pooled = sum(observed) / len(observed)
    scenario_a = simulate_power(observed, lambdas, config.main_repeats, random.Random(SEED))
    scenario_b = simulate_power([pooled] * len(config.main), lambdas, config.main_repeats, random.Random(SEED))
    return {
        "design": {"tasks": len(config.main), "repeats": config.main_repeats, "conditions": 2,
                   "simulations_per_point": POWER_SIMULATIONS, "bootstrap_draws": BOOTSTRAP_DRAWS,
                   "seed": SEED},
        "scenario_A_observed_feedback_only_task_rates": {
            "baseline_task_rates": {t: round(p, 4) for t, p in zip(config.main, observed)}, **scenario_a},
        "scenario_B_homogeneous_baseline": {"baseline_task_rate": round(pooled, 4), **scenario_b},
        "bootstrap_resolution_all_other_tasks_tied": resolution,
        "unique_bootstrap_inputs_evaluated": len(_INTERVAL_CACHE),
    }


# --------------------------------------------------------------------------- (e) failures


def failure_taxonomy(main):
    runs = []
    for run in main:
        if all(run["held_out"]):
            continue
        failed = [i for i, ok in enumerate(run["held_out"]) if not ok]
        limited = token_limited(run)
        if limited and run["solution"] == "":
            category = "token_limit_empty_submission"
        elif limited:
            category = "token_limit_fallback_to_earlier_program"
        elif not all(run["development"]):
            category = "fails_development_at_final_scoring"
        else:
            category = "passes_development_fails_held_out"
        if len(failed) == len(run["held_out"]):
            pattern = "fails_all_10"
        elif set(failed) <= {0, 1}:
            pattern = "fails_only_largest_two_(indices_0-1)"
        elif set(failed) & {0, 1}:
            pattern = "fails_largest_and_other_cases"
        else:
            pattern = "fails_only_other_cases_(not_indices_0-1)"
        runs.append({
            "run": rid(run), "condition": run["condition"], "category": category, "held_out_pattern": pattern,
            "failed_held_out_indices": failed, "held_out_passed": sum(run["held_out"]),
            "development_passed": sum(run["development"]),
            "checked": any("feedback" in s for s in run["steps"]),
        })
    by = lambda key: {c: dict(Counter(r[key] for r in runs if r["condition"] == c)) for c in CONDITIONS}  # noqa: E731
    return {
        "total_held_out_failures": len(runs),
        "by_condition": dict(Counter(r["condition"] for r in runs)),
        "category_counts_by_condition": by("category"),
        "held_out_pattern_counts_by_condition": by("held_out_pattern"),
        "runs": runs,
    }


# --------------------------------------------------------------------------- (e2) fixture literals

FIXTURE_MIN_CHARS = 5


def fixture_literal_search(main):
    """Search visible-condition final programs for the development cases shown in their prompts.

    A fixture counts as copied when its stripped input or expected output, of at least
    FIXTURE_MIN_CHARS characters, appears in the final program as a substring, either exactly
    or after collapsing every run of whitespace to one space in both strings.
    """
    collapse = lambda text: " ".join(text.split())  # noqa: E731
    programs, inputs, outputs, hits = 0, 0, 0, []
    for run in main:
        if run["condition"] != VIS or not run["solution"]:
            continue
        fixtures = next(json.loads(step["prompt"])["development_fixtures"] for step in run["steps"]
                        if "development_fixtures" in json.loads(step["prompt"]))
        programs += 1
        code = run["solution"]
        for fixture in fixtures:
            for kind in ("input", "output"):
                text = fixture[kind].strip()
                if len(text) < FIXTURE_MIN_CHARS:
                    continue
                if kind == "input":
                    inputs += 1
                else:
                    outputs += 1
                if text in code or collapse(text) in collapse(code):
                    hits.append({"run": rid(run), "kind": kind, "text": text[:40]})
    return {"min_chars": FIXTURE_MIN_CHARS, "nonempty_visible_programs": programs,
            "fixture_inputs_checked": inputs, "fixture_outputs_checked": outputs, "matches": hits}


# --------------------------------------------------------------------------- (f) reviews


def reviews(main):
    directory = OUT / "main" / "reviews"
    index = {audit_id(run): rid(run) for run in gaps(main)}
    with (directory / "review.csv").open(newline="", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    with (directory / "adjudication.csv").open(newline="", encoding="utf-8") as file:
        adjudication_rows = list(csv.DictReader(file))
    summary = review_summary(main, directory)
    return {
        "eligible_dev_pass_held_out_fail_runs": index,
        "review_csv": [{"review_id": r["review_id"], "run": index.get(r["review_id"]), "label": r["label"],
                        "evidence": r["evidence"]} for r in rows],
        "review_csv_label_counts": dict(Counter(r["label"] for r in rows)),
        "files_present": sorted(p.name for p in directory.iterdir()),
        "reviewer_1_csv_exists": (directory / "reviewer_1.csv").exists(),
        "reviewer_2_csv_exists": (directory / "reviewer_2.csv").exists(),
        "adjudication_csv_rows": len(adjudication_rows),
        "summarize_main_review_output": json.loads(json.dumps(summary)),
    }


# --------------------------------------------------------------------------- (g) ledger


def ledger(main, pilot):
    calls = read_json(OUT / "cost.json")
    steps = {}
    for split, runs in (("pilot", pilot), ("main", main)):
        for run in runs:
            for step in run["steps"]:
                steps[step["call_id"]] = (split, rid(run), step)
    status = Counter(call["status"] for call in calls)
    settled = [i for i, call in enumerate(calls) if call["status"] == "settled"]
    usage_mismatch = [i for i in settled if i in steps and steps[i][2].get("usage") != calls[i].get("usage")]
    main_ids = [i for i, (split, _, _) in steps.items() if split == "main"]
    unsettled = [i for i, call in enumerate(calls) if call["status"] != "settled"]
    usd = lambda ids: round(math.fsum(calls[i]["estimated_usd"] for i in ids), 6)  # noqa: E731  (exact, version-independent)
    return {
        "entries": len(calls),
        "status_counts": dict(status),
        "saved_steps_with_call_id": len(steps),
        "settled_call_ids_without_saved_step": [i for i in settled if i not in steps],
        "saved_steps_whose_call_id_is_not_settled": sorted(i for i in steps if calls[i]["status"] != "settled"),
        "settled_usage_differs_from_step_usage": usage_mismatch,
        "every_settled_call_maps_to_a_saved_step": all(i in steps for i in settled),
        "main_call_id_range": [min(main_ids), max(main_ids)],
        "unsettled_call_id_range": [min(unsettled), max(unsettled)] if unsettled else None,
        "estimated_usd": {
            "settled": usd(settled),
            "reserved_never_settled": usd([i for i, c in enumerate(calls) if c["status"] == "reserved"]),
            "rejected": usd([i for i, c in enumerate(calls) if c["status"] == "rejected"]),
            "all_entries": usd(range(len(calls))),
            "completed_runs_pilot_plus_main": usd(steps),
        },
    }


# --------------------------------------------------------------------------- report


def fmt_interval(values):
    return f"[{values[0]:+.1f}, {values[1]:+.1f}] pp"


def markdown(results):
    h, a, t, u, p, f, r, g, s = (results[k] for k in (
        "headline", "actions", "token_limit", "uncertainty", "power", "failures", "reviews", "ledger", "sources"))
    lines = [
        "# Supplementary analysis of the saved Gemini runs",
        "",
        "Generated by `python3 supplementary/extra_analysis.py` from the saved files in `runs/gemini/`.",
        "No API calls were made and no submitted program was executed. Seed 4901 is used for all resampling.",
        "Machine-readable output with every per-run detail: `supplementary/results.json`.",
        "",
        "## 0. Source files vs. the frozen manifest",
        "",
        f"{sum(x['matches_normalised'] for x in s)} of {len(s)} files in `test_visibility/` match "
        "`runs/gemini/experiment.json` `sources_sha256` after CRLF->LF normalisation "
        f"({sum(x['matches_raw'] for x in s)} match as raw bytes). Differing content: "
        + ", ".join(x["file"] for x in s if not x["matches_normalised"]) + ". `analysis.py`, which computes "
        "every statistic below via imported helpers, matches.",
        "",
        "## 1. Headline cross-check (main split)",
        "",
        "| Condition | Held-out all-pass | Development all-pass |",
        "|---|---|---|",
    ]
    for c in CONDITIONS:
        o = h["own_counts_main"][c]
        lines.append(f"| {c} | {o['held_out_all_pass']}/{o['runs']} | {o['development_all_pass']}/{o['runs']} |")
    lines += [
        "",
        f"Held-out difference {h['held_out_difference_pp']:+.1f} pp, task bootstrap "
        f"{fmt_interval(h['held_out_task_bootstrap_95_pp'])}; development difference "
        f"{h['development_difference_pp']:+.1f} pp, {fmt_interval(h['development_task_bootstrap_95_pp'])}. "
        f"Identical to the saved `main/summary.json`: {h['matches_saved_summary_json']}. "
        "Pilot held-out all-pass: " + ", ".join(f"{c} {v}" for c, v in h["pilot_held_out_all_pass"].items()) + ".",
        "",
        "## 2. Checking behaviour and action sequences (a)",
        "",
        "| | Feedback-only | Visible |",
        "|---|---|---|",
    ]
    rowspec = [
        ("Saved model responses", "saved_model_responses"),
        ("Development checks with a verdict", "development_checks_with_verdict"),
        ("PASS / FAIL verdicts", None),
        ("Runs with >=1 check", "runs_with_at_least_one_check"),
        ("Runs finishing without any check", "runs_finishing_without_any_check"),
        ("Runs with any FAIL verdict", "runs_with_any_fail_verdict"),
    ]
    for label, key in rowspec:
        if key is None:
            vals = [f"{a[c]['pass_verdicts']} / {a[c]['fail_verdicts']}" for c in CONDITIONS]
        else:
            vals = [str(a[c][key]) for c in CONDITIONS]
        lines.append(f"| {label} | {vals[0]} | {vals[1]} |")
    vals = [str(a[c]["fail_then_later_pass_repairs"]["count"]) for c in CONDITIONS]
    lines.append(f"| FAIL verdict later followed by a PASS verdict | {vals[0]} | {vals[1]} |")
    vals = [f"{a[c]['final_program_differs_from_last_checked_program']['count_raw']} / "
            f"{a[c]['final_program_differs_from_last_checked_program']['count_after_whitespace_normalisation']}"
            for c in CONDITIONS]
    lines.append(f"| Final program differs from last checked program (raw / ignoring whitespace) | {vals[0]} | {vals[1]} |")
    lines += ["", "Action sequences (count of runs):", ""]
    for c in CONDITIONS:
        lines.append(f"- {c}: " + "; ".join(f"`{k}` x{v}" for k, v in a[c]["action_sequences"].items()))
    unver = [x for c in CONDITIONS for x in a[c]["last_verdict_fail_but_final_program_passes_development"]]
    lines += [
        "",
        "Unverified repairs (last verdict FAIL, then a rewritten final program that passes all development "
        "cases at final scoring, without re-checking): "
        + (", ".join(f"{x['run']} (held-out {x['held_out_passed']}/10)" for x in unver) or "none") + ".",
        "",
        "Visible-condition runs that never checked and whose final program fails development cases that were "
        "shown in their own prompt (final development scores from the saved run):",
        "",
        "| Run | Dev passed | Fixtures in prompt | Token-limit empty submission | Held-out passed |",
        "|---|---|---|---|---|",
    ]
    for x in a[VIS]["unchecked_runs_whose_final_program_fails_development"]:
        lines.append(f"| {x['run']} | {x['development_passed']}/{x['development_total']} | "
                     f"{x['fixtures_in_own_prompt']} | {x['token_limit_empty_submission']} | {x['held_out_passed']}/10 |")
    non_empty = [x for x in a[VIS]["unchecked_runs_whose_final_program_fails_development"]
                 if not x["token_limit_empty_submission"]]
    lines += ["", f"Excluding token-limit empty submissions: {len(non_empty)} runs "
              f"({', '.join(x['run'] for x in non_empty)}).", ""]

    lines += ["## 3. Output-token-limit runs (b)", "",
              "| Run | Turn | Output tokens | Final submission empty | Earlier verdicts |", "|---|---|---|---|---|"]
    for x in t["token_limit_runs"]:
        lines.append(f"| {x['run']} | {x['turn']} | {x['output_tokens']} | {x['final_submission_empty']} | "
                     f"{', '.join(x['earlier_verdicts']) or '-'} |")
    ex = t["excluding_token_limit_runs"]
    ra, rb = ex["rule_A_keep_tasks_with_at_least_one_run_per_condition"], ex["rule_B_complete_tasks_only"]
    lines += [
        "",
        "All token-limit runs failed held-out. Excluding them: "
        + "; ".join(f"{c} {v['held_out_all_pass']}/{v['runs']} ({v['rate_pct']:.1f}%)" for c, v in ex["pass_counts"].items())
        + ".",
        "",
        "Handling of tasks with missing repeats after exclusion "
        f"(remaining repeats: {json.dumps(ex['remaining_repeats_per_task'])}):",
        "",
        f"- Rule A (primary): keep every task with at least one remaining run in each condition; the task's rate in "
        f"a condition is the mean over its remaining repeats, and tasks are weighted equally. {ra['tasks_used']} tasks "
        f"kept (dropped: {ra['tasks_dropped'] or 'none'}). Difference {ra['difference_pp']:+.1f} pp, task bootstrap "
        f"{fmt_interval(ra['task_bootstrap_95_pp'])}.",
        f"- Rule B (as `summarize` does for partial runs): keep only tasks with all 3 repeats in both conditions. "
        f"{rb['tasks_used']} tasks kept (dropped: {', '.join(rb['tasks_dropped'])}). Difference "
        f"{rb['difference_pp']:+.1f} pp, task bootstrap {fmt_interval(rb['task_bootstrap_95_pp'])}.",
        "",
        "## 4. Uncertainty (c)",
        "",
        "| Suite | Difference | Task bootstrap (report) | Two-stage bootstrap | Exact sign-flip p | Non-zero task diffs |",
        "|---|---|---|---|---|---|",
    ]
    for suite, v in u.items():
        lines.append(f"| {suite} | {v['difference_pp']:+.1f} pp | {fmt_interval(v['task_bootstrap_95_pp_(report_method)'])} | "
                     f"{fmt_interval(v['two_stage_bootstrap_95_pp'])} | {v['exact_sign_flip_test']['p_value_two_sided']:.3f} | "
                     f"{v['exact_sign_flip_test']['nonzero_task_differences']} |")
    hv = u["held_out"]
    lines += [
        "",
        f"Held-out: {hv['tasks_3of3_both']} tasks are 3/3 in both conditions and {hv['tasks_0of3_both']} are 0/3 in both; "
        "only " + ", ".join(f"{k} ({v:+.3f})" for k, v in hv["per_task_difference"].items() if v) + " differ.",
        "",
        "Methods. Task bootstrap: `analysis.paired_effect` (resample the 15 per-task differences, 10,000 draws, "
        "2.5/97.5% order statistics samples[249]/samples[9749]). Two-stage bootstrap: resample 15 tasks with "
        "replacement, then independently resample the 3 repeats within each (task, condition) cell, 10,000 draws, "
        "same order statistics. Exact sign-flip test: all 2^15 sign assignments of the 15 per-task differences; "
        "two-sided p = share with |mean| >= observed |mean|.",
        "",
        "## 5. Power and minimum detectable effect (d)",
        "",
        "Design simulated: 15 tasks x 3 repeats x 2 conditions; the same estimator and task bootstrap "
        f"(10,000 draws, seed 4901); {p['design']['simulations_per_point']} simulated experiments per effect size. "
        "'Detected' means the lower end of the 95% task-bootstrap interval is above 0. Effects are applied as "
        "closing a fraction lambda of each task's headroom in the visible arm: q_t = p_t + lambda (1 - p_t). "
        "The true pooled improvement is lambda times the mean headroom.",
        "",
        "- Scenario A (primary): p_t = observed feedback-only rate for each task (11 tasks at 1.0, abc388_c 2/3, "
        "abc400_c 1/3, abc391_d 0, abc396_c 0); mean headroom "
        f"{p['scenario_A_observed_feedback_only_task_rates']['baseline_mean_headroom_pp']:.1f} pp, so the largest "
        "possible true gain is that value. Saturated tasks cannot vary, which makes this scenario optimistic about noise.",
        f"- Scenario B (sensitivity): every task has p_t = {p['scenario_B_homogeneous_baseline']['baseline_task_rate']:.3f} "
        "(the pooled feedback-only rate), so all 15 tasks are noisy. At lambda = 0 the last two columns are the "
        "false-positive rate of the report's interval (nominal 5%).",
        "",
        "| lambda | True gain (pp) | Power A | Power B | Interval excludes 0 either side, A | Same, B |",
        "|---|---|---|---|---|---|",
    ]
    ga, gb = p["scenario_A_observed_feedback_only_task_rates"]["grid"], p["scenario_B_homogeneous_baseline"]["grid"]
    for x, y in zip(ga, gb):
        lines.append(f"| {x['lambda_headroom_closed']:.1f} | {x['true_pooled_improvement_pp']:.1f} | "
                     f"{x['power_interval_lower_above_0']:.3f} | {y['power_interval_lower_above_0']:.3f} | "
                     f"{x['rate_interval_excludes_0']:.3f} | {y['rate_interval_excludes_0']:.3f} |")
    mde_a = p["scenario_A_observed_feedback_only_task_rates"]["smallest_effect_with_power_at_least_80pct_pp"]
    mde_b = p["scenario_B_homogeneous_baseline"]["smallest_effect_with_power_at_least_80pct_pp"]
    na = "none: 80% power is not reached even at the largest possible gain"
    lines += [
        "",
        f"Smallest true gain with >=80% power: scenario A {na if mde_a is None else f'{mde_a:.1f} pp'}; "
        f"scenario B {na if mde_b is None else f'{mde_b:.1f} pp'}. Monte Carlo SE of each power value <= 0.012.",
        "",
        "Resolution of the task bootstrap when all other tasks tie (k tasks at +1/3, 15-k at 0):",
        "",
    ]
    lines += [f"- k={x['tasks_with_plus_one_third']}: {fmt_interval(x['interval_pp'])}, excludes 0: {x['excludes_0']}"
              for x in p["bootstrap_resolution_all_other_tasks_tied"]]
    lines += [
        "",
        "Assumptions: repeats are independent Bernoulli draws given the task's pass probability; the feedback-only "
        "arm's true task rates equal the observed ones (A) or the pooled rate (B); the treatment never lowers a "
        "task's rate; held-out outcomes are all-or-nothing per run as in the report. Interval computation uses a "
        "re-implementation of `paired_effect` on integer differences, checked against `paired_effect` itself.",
        "",
        "## 6. Failure taxonomy (e)",
        "",
        f"All {f['total_held_out_failures']} held-out failures in main ({json.dumps(f['by_condition'])}).",
        "",
        "| Category | Feedback-only | Visible |", "|---|---|---|",
    ]
    cats = sorted({x["category"] for x in f["runs"]})
    for cat in cats:
        lines.append(f"| {cat} | {f['category_counts_by_condition'][FB].get(cat, 0)} | "
                     f"{f['category_counts_by_condition'][VIS].get(cat, 0)} |")
    lines += ["", "| Held-out failure pattern | Feedback-only | Visible |", "|---|---|---|"]
    for pat in sorted({x["held_out_pattern"] for x in f["runs"]}):
        lines.append(f"| {pat} | {f['held_out_pattern_counts_by_condition'][FB].get(pat, 0)} | "
                     f"{f['held_out_pattern_counts_by_condition'][VIS].get(pat, 0)} |")
    lines += ["", "| Run | Category | Pattern | Failed held-out indices | Dev passed | Checked |", "|---|---|---|---|---|---|"]
    for x in f["runs"]:
        lines.append(f"| {x['run']} | {x['category']} | {x['held_out_pattern']} | {x['failed_held_out_indices']} | "
                     f"{x['development_passed']}/4 | {x['checked']} |")
    lines += [
        "",
        "Index convention: in the current `dataset.py`, held-out indices 0 and 1 are the two largest eligible "
        "cases and indices 2-9 are the next cases in a seeded hash order, so they are not necessarily small. "
        "Case sizes, outputs and timeout-vs-wrong-answer are not saved in the run files, so the taxonomy cannot "
        "separate timeouts from wrong answers. `dataset.py` differs from its manifest hash, so this ordering is "
        "that of the shipped code; it could not be confirmed offline for the frozen version.",
        "",
        "## 6b. Fixture literals in visible-condition programs",
        "",
        f"Searched {results['fixture_literals']['nonempty_visible_programs']} non-empty visible-condition final "
        f"programs for the development cases shown in their prompts: "
        f"{results['fixture_literals']['fixture_inputs_checked']} fixture inputs and "
        f"{results['fixture_literals']['fixture_outputs_checked']} expected outputs of at least "
        f"{results['fixture_literals']['min_chars']} characters (counted per program), matched as substrings "
        f"exactly or after collapsing whitespace. Matches: {len(results['fixture_literals']['matches'])}"
        + (f" {json.dumps(results['fixture_literals']['matches'])}." if results['fixture_literals']['matches'] else ".")
        + " Shorter outputs such as `Yes`, `No` and `0` also appear in ordinary solutions, so they are not searched.",
        "",
        "## 7. Review labels (f)",
        "",
    ]
    for x in r["review_csv"]:
        lines.append(f"- {x['review_id']} = {x['run']}: `{x['label']}`. Evidence: {x['evidence']}")
    lines += [
        "",
        f"`review.csv` labels: {json.dumps(r['review_csv_label_counts'])}. `summarize main` reports "
        f"{json.dumps(r['summarize_main_review_output']['counts_by_condition'])} because "
        "`analysis.review_summary` only reads `reviewer_1.csv`, `reviewer_2.csv` and `adjudication.csv` "
        f"(reviewer_1.csv present: {r['reviewer_1_csv_exists']}; reviewer_2.csv present: {r['reviewer_2_csv_exists']}; "
        f"adjudication.csv data rows: {r['adjudication_csv_rows']}). The two-reviewer workflow was not used; only one "
        "review exists, in `review.csv`.",
        "",
        "## 8. API cost ledger (g)",
        "",
        f"`cost.json` has {g['entries']} entries: {json.dumps(g['status_counts'])}. Every settled call ID maps to a "
        f"saved step: {g['every_settled_call_maps_to_a_saved_step']} ({g['saved_steps_with_call_id']} saved steps in "
        f"pilot+main; settled IDs without a step: {g['settled_call_ids_without_saved_step'] or 'none'}; steps whose ID "
        f"is not settled: {g['saved_steps_whose_call_id_is_not_settled'] or 'none'}; usage mismatches: "
        f"{g['settled_usage_differs_from_step_usage'] or 'none'}). Main-run call IDs span {g['main_call_id_range']}; "
        f"unsettled entries span {g['unsettled_call_id_range']}.",
        "",
        "Estimated USD (paid-tier equivalent rates recorded in the manifest): "
        + ", ".join(f"{k} ${v:.4f}" for k, v in g["estimated_usd"].items()) + ".",
        "",
    ]
    return "\n".join(lines)


def main():
    manifest = read_json(OUT / "experiment.json")
    config = Config(**manifest["config"])
    pilot, main_runs = load("pilot", config), load("main", config)
    head = headline(main_runs, pilot, config)
    results = {
        "seed": SEED,
        "sources": check_sources.compare(),
        "headline": head,
        "actions": action_analysis(main_runs),
        "token_limit": token_limit_analysis(main_runs, config),
        "uncertainty": uncertainty(main_runs, config, head),
        "power": power_analysis(main_runs, config),
        "failures": failure_taxonomy(main_runs),
        "fixture_literals": fixture_literal_search(main_runs),
        "reviews": reviews(main_runs),
        "ledger": ledger(main_runs, pilot),
    }
    head.pop("_summary")
    (HERE / "results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (HERE / "results.md").write_text(markdown(results), encoding="utf-8")
    print(f"Wrote {HERE / 'results.json'} and {HERE / 'results.md'}")


if __name__ == "__main__":
    main()
