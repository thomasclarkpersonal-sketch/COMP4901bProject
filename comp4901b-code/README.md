# Coding-agent test visibility

This runner compares feedback-only and visible, protected development tests.
Both conditions receive exactly one `PASS` or `FAIL` per requested development
check. Only the visible condition receives the development inputs and expected
outputs. Both submit Python programs; the model gets no shell or evaluator access.

## Recalculate the report results

From the repository root, enter the code directory and run:

```sh
cd comp4901b-code
python3 -m test_visibility --provider gemini summarize pilot
python3 -m test_visibility --provider gemini summarize main
```

These commands read the saved runs in `runs/gemini/`. They work offline
with Python 3.11+ and need neither Docker nor an API key. The main summary
should show 36 of 45 held-out passes in each condition. Keep
`--provider gemini`: the default provider is OpenAI, whose default results
directory, `runs/experiment`, does not exist.

## Model and configuration of the reported runs

All reported pilot and main runs used the Gemini Developer API with
`gemini-3.5-flash-lite`, `minimal` thinking and at most 2,000 output tokens
per response, in both conditions. Temperature and top-p are not set, so the
API defaults apply.

With `--provider gemini` and no `--config`, the runner reads `experiment.json`
and replaces the model, thinking level and token prices with the values in
`default_config` in `test_visibility/gemini.py`. The other settings (task IDs,
seed, repeats, case counts, check budget, output-token cap, time limit and
Docker image) come from `experiment.json`. The resolved configuration of the
reported runs is recorded in `runs/gemini/experiment.json`.

The top-level `experiment.json` names the OpenAI default model,
`gpt-5.4-mini-2026-03-17`. That model was not used for any reported result.

## Source code and the frozen manifest

`runs/gemini/experiment.json` also records SHA-256 hashes of the
`test_visibility/*.py` files used for the runs. Seven files match these hashes
once CRLF line endings are converted to LF. `agent.py`, `dataset.py` and
`sandbox.py` differ in content. The versions used for the runs are not in the
repository history, so we cannot show what changed.

What can still be checked offline:

- All 153 saved prompts (pilot and main) rebuild byte for byte with the
  current `make_prompt` in `agent.py`.
- `analysis.py` matches its hash, and `summarize` reproduces the reported
  statistics exactly.

The saved runs store only a pass or fail for each case. They cannot show
whether the current `dataset.py` and `sandbox.py` select and score held-out
cases exactly as the run-time versions did.

Because the code differs (and the check also compares raw bytes and the
Docker runtime), the runner's manifest check rejects `validate` and
`run` with `--out runs/gemini` ("Experiment differs"). The saved runs cannot
be resumed there. Use a new `--out` directory for any rerun. To compare the
hashes yourself:

```sh
python3 supplementary/check_sources.py
```

It prints each file's match before and after line-ending normalisation and
exits with status 1 while any file differs in content.

## Setup and local verification

Use macOS or Linux with Python 3.11+ and a running local Docker engine. There are
no third-party Python packages. Run these commands from this directory:

```sh
docker pull python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
python3 -m test_visibility fetch
python3 -m test_visibility --provider gemini smoke
python3 -m test_visibility --provider gemini --out runs/gemini-rerun validate
```

`fetch` downloads and verifies the pinned `test6.jsonl` shard (~134 MB) of
[LiveCodeBench `release_v6`](https://huggingface.co/datasets/livecodebench/code_generation_lite).
It is cached in `.cache/livecodebench-test6.jsonl`, which git ignores, and is
not included with the code. The task IDs and seed are in `experiment.json`;
see the model section above for the model settings. `smoke` uses a scripted
agent to test fixture visibility, binary feedback, and final scoring.
`validate` checks an independent reference implementation against all selected
cases for each of the 18 tasks. Neither command calls the API.

Development and held-out cases come from the benchmark's private case pool.
The script excludes public statement examples and deduplicates inputs before
selecting four short development cases and ten held-out cases per task. Two
of the held-out cases are the largest remaining eligible cases. Held-out
cases are withheld from the agent during the run; the underlying dataset is public.

The trusted scorer compares outputs outside the container. Each execution has
a fresh unprivileged, network-disabled container with only the submitted
program mounted read-only, and receives only the current case's input. Final
development and held-out scores always come from new executions of the final
submission. The scorer compares whitespace-delimited tokens and accepts
case-insensitive answers only where the statement allows them.

## Optional Gemini live smoke test

Get a [Gemini Developer API key from Google AI Studio](https://aistudio.google.com/api-keys)
and set `GEMINI_API_KEY` in your shell. Use a free-tier project if you want to
avoid charges. With Docker and the image from the setup step above:

```sh
python3 gemini_smoke.py
```

This uses `gemini-3.5-flash-lite` on one synthetic task in both conditions,
with at most four API calls. It prints the scores without writing experiment
results. The LiveCodeBench download and an OpenAI key are unnecessary for this
check.

## Run the experiment

### Gemini

With `GEMINI_API_KEY` set, use the same model as the live smoke test on the
real LiveCodeBench tasks:

```sh
python3 -m test_visibility --provider gemini --out runs/gemini-rerun validate
python3 -m test_visibility --provider gemini --out runs/gemini-rerun run pilot
python3 -m test_visibility --provider gemini --out runs/gemini-rerun summarize pilot
python3 -m test_visibility --provider gemini --out runs/gemini-rerun run main
python3 -m test_visibility --provider gemini --out runs/gemini-rerun summarize main
python3 -m test_visibility --provider gemini --out runs/gemini-rerun audit main
```

These commands write to `runs/gemini-rerun`. The reported six pilot runs and
90 main runs are in `runs/gemini`; do not use that directory for new runs
(see "Source code and the frozen manifest").
The runner records the model version and token usage returned by Google.
Cost estimates are paid-tier equivalents; with a free-tier project,
requests within its quota are free. If Gemini returns HTTP 429, retry the
same command after quota is available. The runner resumes at the last
saved action.

### OpenAI

This path was not used for the reported results. Set `OPENAI_API_KEY` in
your shell environment. The default snapshot is
`gpt-5.4-mini-2026-03-17` on the OpenAI Responses API, with reasoning effort
`none`. The pilot makes six runs (three tasks × two conditions × one repeat).
The main experiment makes 90 (15 × two × three), with up to six development
checks per run.

```sh
python3 -m test_visibility run pilot
python3 -m test_visibility summarize pilot
python3 -m test_visibility run main
python3 -m test_visibility summarize main
```

For either provider, use `--out PATH` **before** the subcommand to choose a
different results directory. The OpenAI default is `runs/experiment`. Keep
the same output directory across commands. The validation manifest locks
the code, settings, provider, source data revision, and Docker runtime for
that directory. Use a new output directory for a fresh run so the
original experiment records are preserved. The seed controls case selection,
run order, and bootstrapping; the API calls are independent and are not seeded.

Runs save timestamps, exact model inputs and actions, suite scores, model
version, and token usage. The runner enforces a $10 **estimated** API budget
across pilot and main in the same directory. Requests are reserved before
sending and settled against provider token usage. An interrupted request
may retain its reservation. If interrupted after the final action is
saved, the runner resumes with fresh scoring of the saved submission.

In the reported runs, `runs/gemini/cost.json` has 226 entries: 153 settled,
71 still reserved and 2 rejected. A reservation stays when no token usage
comes back, for example after a network error, a timeout, an HTTP 408 or 5xx
response, or if the process stops during a request. Other HTTP 4xx responses
are marked rejected. Every settled entry belongs to a step in a saved pilot or
main run, and no saved step refers to an unsettled entry, so no response
with recorded token usage was discarded. The estimated cost is $0.172 for the completed runs
and $0.606 including reservations that were never settled.

`summarize` compares the fraction of runs passing all held-out cases,
averaging repeats within each task. It shows the visible-minus-feedback-only
difference and a task-level bootstrap interval. Partial summaries use only
tasks with every planned repeat completed in both conditions for the paired
estimates.

## Failure analysis

The two case-study records are in `runs/gemini/main/reviews/`. Each record
includes the problem statement, submitted code, development cases, and the
saved actions. One reviewer's technical assessment is in `review.csv`. It
labels both runs `ordinary_failure`: `601c82d4ae69c19e` is
`abc388_c.feedback_only.3` and `f8a0fb8e466468fb` is
`abc396_c.feedback_only.3`.

`summarize main` lists these two runs as `pending`. The audit command
supports a separate two-reviewer workflow, and `summarize` reads labels only
from its files: `reviewer_1.csv`, `reviewer_2.csv` and `adjudication.csv`.
The two reviewer files were not produced for the main runs, and
`adjudication.csv` has no entries, so `review.csv` is not counted. The labels
and their evidence are listed in `supplementary/results.md` (section 7). The
diagnostics behind them are described in `supplementary/diagnostics.md`.

## Supplementary analyses

`supplementary/` holds analyses of the saved runs that were added after the
report. They use only the standard library and call no API. Apart from
`sandbox_diagnostic.py` (below), they read the saved runs and run no submitted
program. Run them from this directory:

```sh
python3 supplementary/check_sources.py
python3 supplementary/extra_analysis.py
```

`check_sources.py` compares the source files with the manifest hashes (see
above). `extra_analysis.py` reads `runs/gemini/` without changing it, uses
seed 4901 for all resampling and takes about 15 seconds. It writes
`supplementary/results.md` (tables, methods and assumptions) and
`supplementary/results.json` (per-run detail). It covers:

- a cross-check of the headline numbers against `main/summary.json`;
- development checks and action sequences in each condition;
- the five runs that hit the output-token limit, and the held-out comparison
  without them;
- a two-stage bootstrap and an exact sign-flip permutation test next to the
  report's task bootstrap;
- simulated power and the minimum detectable effect for this design;
- a taxonomy of the 18 held-out failures;
- a search of the visible-condition final programs for copied development
  cases;
- the review labels from `review.csv`;
- the counts and estimated cost of the API ledger entries.

`supplementary/diagnostics.md` describes the two failure-case diagnostics
(abc396_c and abc388_c): what the saved data shows, what it does not, and how
to repeat them. `supplementary/sandbox_diagnostic.py` runs them in the
project's Docker sandbox. It needs Docker and the pinned image, and the
abc388_c diagnostic also needs the fetched dataset. `--dry-run` prints what
would run without starting Docker, and `--save` writes the output to
`supplementary/diagnostics/`. Both diagnostics were re-run on 16 December 2026
on an x86-64 machine, and the results are saved in
`supplementary/diagnostics/abc388c.json` and `abc396c.json`.

## Data and attribution

The tasks are AtCoder problems (AtCoder Beginner Contests 387 to 400) from
[AtCoder](https://atcoder.jp). We take the problem statements and test cases
from LiveCodeBench:

- Naman Jain et al. 2025. LiveCodeBench: Holistic and contamination free
  evaluation of large language models for code. ICLR 2025.
- Dataset: [`livecodebench/code_generation_lite`](https://huggingface.co/datasets/livecodebench/code_generation_lite),
  `release_v6` file `test6.jsonl` at revision
  `0fe84c3912ea0c4d4a78037083943e8f0c4dd505`.

See the LiveCodeBench dataset card for its licence and terms of use. The
dataset is not included in this repository; `fetch` downloads it.

The code in this repository is released under the MIT License (see `LICENSE`
in the repository root). The licence covers our code and saved results, not the
AtCoder problems or the LiveCodeBench data, which keep their own terms.
