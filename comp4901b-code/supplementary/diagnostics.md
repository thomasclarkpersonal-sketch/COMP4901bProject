# Failure-case diagnostics (abc396_c and abc388_c)

These are the two runs that passed all four development cases but failed at
least one held-out case (both feedback-only). Report Section 7 and
`runs/gemini/main/reviews/review.csv` describe one diagnostic for each. This
note records what the saved data shows, what it does not show, and exact
commands to repeat both diagnostics in the project's Docker sandbox.

Both diagnostics were re-run on 16 December 2026 with the helper script below,
and the results are saved in `supplementary/diagnostics/abc396c.json` and
`supplementary/diagnostics/abc388c.json`. When `docker image inspect` was run on the machine used
to write this note, it reported the pinned image digest as `amd64`. The
manifest's `runtime` field records `arm64`, the Apple M4 used for the
experiment.

## Helper script

`supplementary/sandbox_diagnostic.py` runs a saved final program through
`DockerScorer.run_case` from `test_visibility/sandbox.py`. That is the same
container command and limits as the experiment: no network, read-only root,
user 65534, 1 CPU, 256 MiB, and `timeout --signal=KILL`. It prints the
program's output, pass/fail and wall time. With `--save` it also writes a JSON
record to `supplementary/diagnostics/`. With `--dry-run` it shows the input
without starting Docker. It modifies nothing under `test_visibility/` or
`runs/`.

Caveat: `sandbox.py` and `dataset.py` in the shipped tree do not match their
frozen manifest hashes (`python3 supplementary/check_sources.py`), so the rerun
uses the shipped scorer and case selection. For abc388_c, the script checks
that the re-derived development cases equal the fixtures saved in the visible
run prompts before it trusts the held-out split.

Prerequisites (from `comp4901b-code/`):

```sh
docker pull python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
python3 -m test_visibility fetch      # only needed for abc388_c (~134 MB, verified by SHA-256)
```

## 1. abc396_c: logic error (review f8a0fb8e466468fb)

Run `abc396_c.feedback_only.3`: `check:PASS -> finish`. Final scoring was 4/4
development and 9/10 held-out, failing held-out index 7 only. That is not one
of the two largest cases, indices 0 and 1.

Counterexample from the report and review: black values (1, -100), white
values (10, 1). Program input:

```
2 2
1 -100
10 1
```

- Correct answer: **11** (black ball 1 plus white ball 10; one black ball and
  one white ball, so the constraint holds). The helper confirms this by
  exhaustive search over all valid selections, without using any saved
  program.
- Saved program: it prints **0** when run in the sandbox
  (`diagnostics/abc396c.json`), as report Section 7.2 and `review.csv` say.
- A static trace of the saved program (reading the code, not running it) also
  gives 0. It takes the positive black ball (1) and both positive white balls
  (10, 1): sum 12, 1 black vs 2 white. It then adds the next black ball (-100):
  sum -88, 2 vs 2, so the answer is max(0, -88) = 0. It then removes the white
  ball 1 (-89) and then the white ball 10 (-99), and never removes the -100
  black ball. The answer stays 0. This matches the review's explanation: the
  program keeps an unneeded negative-value black ball after it drops a white
  ball.

Command:

```sh
python3 supplementary/sandbox_diagnostic.py abc396c --save
```

Expected: `"stdout": "0"`, `"passes": false`, with expected output 11.

Equivalent manual command, a subset of the sandbox flags (use the helper for
the exact flags):

```sh
mkdir -p /tmp/diag396 && chmod 755 /tmp/diag396
python3 -c "import json; print(json.load(open('runs/gemini/main/runs/abc396_c.feedback_only.3.json'))['solution'], end='')" > /tmp/diag396/solution.py
printf '2 2\n1 -100\n10 1\n' | docker run --rm -i --pull never --network none --read-only \
  --user 65534:65534 --cap-drop ALL --security-opt no-new-privileges --pids-limit 32 \
  --cpus 1 --memory 256m --memory-swap 256m \
  --mount type=bind,source=/tmp/diag396,target=/submission,readonly \
  python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 \
  timeout --signal=KILL 3 python3 -I -B /submission/solution.py
```

## 2. abc388_c: suspected timeout (review 601c82d4ae69c19e)

Run `abc388_c.feedback_only.3`: `check:PASS -> finish`. Final scoring was 4/4
development and 7/10 held-out, failing held-out indices **[0, 1, 4]**. In
`dataset.py`, held-out indices 0 and 1 are the two largest remaining eligible
cases, so two of the three failures are on the largest inputs. Index 4 is
from the hash-ordered remainder. The rerun records the case sizes: indices 0, 1
and 4 are 292,993, 261,305 and 243,163 bytes, the three largest held-out cases;
the other seven are at most 690 bytes. The final program
computes `sum(counts[unique_sizes[k]] for k in range(j))` inside the loop over
distinct sizes. That is quadratic in the number of distinct sizes, with N up
to 5 x 10^5, which is consistent with a timeout under the 3-second limit. The
run files store only pass/fail per case, not stdout, so they cannot tell a
timeout from a wrong answer.

Report Section 7.2 says: "On a diagnostic rerun, one failed case produced the
expected output with a longer time limit." **The original rerun output was not
saved.** No file in the repository records which case was rerun, the time
limit used, the runtime or the output. The `review.csv` evidence for this run
cites the report, and the report cites the review, so neither is independent
evidence. `short_held_out_counterexamples` in `601c82d4ae69c19e.json` is empty
because every failed case is over 512 bytes.

The 16 December rerun (`diagnostics/abc388c.json`) replaces it. All three
failed cases timed out at the 3-second limit, and all three printed the
expected output with 10-second and 30-second limits. Wall times including
container start were 6.9 to 10.1 s at the 10-second limit. The rerun used the
pinned image on an x86-64 machine, not the Apple M4 used for the experiment,
and `development_split_matches_saved_prompt` was `true`.

Command (requires the cached dataset):

```sh
python3 supplementary/sandbox_diagnostic.py abc388c --seconds 3 10 30 --save
```

For each failed index (0, 1, 4) and each time limit, the script reports
whether the output matches and the wall time. The wall time includes container
start-up, so it is an upper bound on the program's runtime. At 3 s the result
should reproduce the saved failure. If it does not, the original failure was
near the limit, which is itself worth reporting: timing depends on hardware
and load. The report says the experiment ran on an Apple M4, and the runner's
default is four parallel containers (`--workers 4`). The helper runs one
container at a time.
The output also includes `development_split_matches_saved_prompt` (it must be
`true`) and the byte size of every held-out case.
