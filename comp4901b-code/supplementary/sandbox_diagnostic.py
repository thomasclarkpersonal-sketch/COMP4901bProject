"""Re-run the two failure-case diagnostics in the project's Docker sandbox.

Usage (from comp4901b-code/; see supplementary/diagnostics.md):
    python3 supplementary/sandbox_diagnostic.py abc396c [--dry-run] [--save]
    python3 supplementary/sandbox_diagnostic.py abc388c [--seconds 3 10 30] [--dry-run] [--save]

abc396c  runs the saved final program of abc396_c.feedback_only.3 on the
         hand-made counterexample N=2, M=2, B=(1, -100), W=(10, 1). The correct
         answer (11) is computed here by exhaustive search, independently of any
         saved program.
abc388c  re-scores the saved final program of abc388_c.feedback_only.3 on the
         held-out cases it failed, once per time limit given with --seconds.
         Needs the pinned dataset (python3 -m test_visibility fetch) because the
         held-out cases are not stored in the run files.

Model-generated programs are executed only inside the sandbox from
test_visibility/sandbox.py (DockerScorer.run_case: no network, read-only,
unprivileged, 1 CPU, 256 MiB). Needs Docker and the pinned python:3.12 image.
--dry-run prints what would be executed without starting Docker.
--save writes the output to supplementary/diagnostics/<name>.json.
Nothing under test_visibility/ or runs/ is modified.
"""

import argparse
import itertools
import json
import sys
import time
from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from test_visibility import dataset  # noqa: E402
from test_visibility.config import Config  # noqa: E402
from test_visibility.dataset import Case  # noqa: E402
from test_visibility.sandbox import DockerScorer, matches  # noqa: E402

OUT = ROOT / "runs" / "gemini"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def saved_run(name):
    return read_json(OUT / "main" / "runs" / f"{name}.json")


def brute_force_abc396c(black, white):
    """Maximum total value over all selections with #black >= #white."""
    best = 0
    for nb in range(len(black) + 1):
        for chosen_b in itertools.combinations(black, nb):
            for nw in range(nb + 1):
                for chosen_w in itertools.combinations(white, min(nw, len(white))):
                    best = max(best, sum(chosen_b) + sum(chosen_w))
    return best


def execute(scorer, solution, case):
    """Run one case exactly as DockerScorer.score does, but keep stdout and wall time."""
    with TemporaryDirectory(prefix="test-visibility-diag-") as directory:
        folder = Path(directory).resolve()
        folder.chmod(0o755)
        (folder / "solution.py").write_text(solution, encoding="utf-8")
        (folder / "solution.py").chmod(0o644)
        start = time.perf_counter()
        stdout = scorer.run_case(folder, case)
        elapsed = time.perf_counter() - start
    return {
        "stdout": None if stdout is None else stdout.decode(errors="replace").strip(),
        "timed_out_or_error": stdout is None,
        "passes": matches(stdout, case.output, False),
        "wall_seconds_including_container_start": round(elapsed, 3),
    }


def abc396c(config, args):
    run_name = "abc396_c.feedback_only.3"
    black, white = (1, -100), (10, 1)
    expected = brute_force_abc396c(black, white)
    case = Case(f"{len(black)} {len(white)}\n{' '.join(map(str, black))}\n{' '.join(map(str, white))}\n",
                str(expected))
    report = {"run": run_name, "input": case.input, "expected_output_by_exhaustive_search": expected,
              "time_limit_seconds": config.case_seconds}
    if args.dry_run:
        report["program"] = saved_run(run_name)["solution"]
        return report
    scorer = DockerScorer(config, workers=1)
    report["docker_runtime"] = scorer.runtime
    report["result"] = execute(scorer, saved_run(run_name)["solution"], case)
    return report


def abc388c(config, args):
    run_name = "abc388_c.feedback_only.3"
    run = saved_run(run_name)
    failed = [i for i, ok in enumerate(run["held_out"]) if not ok]
    report = {"run": run_name, "saved_held_out": run["held_out"], "failed_indices": failed,
              "time_limits_seconds": args.seconds}
    if not args.dataset.exists():
        raise SystemExit(f"{args.dataset} not found. Run: python3 -m test_visibility fetch")
    task = dataset.load_tasks(args.dataset, config)["abc388_c"]
    shown = json.loads(saved_run("abc388_c.visible_protected.1")["steps"][0]["prompt"])["development_fixtures"]
    report["development_split_matches_saved_prompt"] = shown == [asdict(c) for c in task.development]
    report["held_out_case_bytes"] = [case.size for case in task.held_out]
    if args.dry_run:
        return report
    report["results"] = []
    for seconds in args.seconds:
        scorer = DockerScorer(replace(config, case_seconds=seconds), workers=1)
        report["docker_runtime"] = scorer.runtime
        for index in failed:
            outcome = execute(scorer, run["solution"], task.held_out[index])
            outcome.pop("stdout")  # large numeric output; pass/fail is what matters
            report["results"].append({"time_limit_seconds": seconds, "held_out_index": index, **outcome})
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("diagnostic", choices=("abc396c", "abc388c"))
    parser.add_argument("--seconds", type=int, nargs="+", default=[3, 10, 30],
                        help="abc388c: time limits to try (3 is the experiment's limit)")
    parser.add_argument("--dataset", type=Path, default=ROOT / dataset.DEFAULT_PATH)
    parser.add_argument("--dry-run", action="store_true", help="show what would run; do not start Docker")
    parser.add_argument("--save", action="store_true", help="write supplementary/diagnostics/<name>.json")
    args = parser.parse_args()
    config = Config(**read_json(OUT / "experiment.json")["config"])
    report = (abc396c if args.diagnostic == "abc396c" else abc388c)(config, args)
    report["generated_at"] = datetime.now(timezone.utc).isoformat()
    report["dry_run"] = args.dry_run
    text = json.dumps(report, indent=2)
    print(text)
    if args.save and not args.dry_run:
        path = HERE / "diagnostics" / f"{args.diagnostic}.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(text + "\n", encoding="utf-8")
        print(f"Saved {path}", file=sys.stderr)


if __name__ == "__main__":
    main()
