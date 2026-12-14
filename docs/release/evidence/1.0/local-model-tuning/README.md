# Local model tuning, gpt-oss:20b with Kokoro (2026-12-13)

Measured on an Apple M4 Pro, 48 GB, with Ollama 0.40.22. Sample learners only
("Sam"); no family data. These are tuning measurements, not Run 1 and not Mac
acceptance.

| File | What it holds |
|---|---|
| `results.json` | tool-call results by setting (`optcheck.py`) |
| `thinking.json` | low, medium and high, 30 turns each |
| `with-voice.json`, `with-voice-medium.json` | 30 spoken turns at low and at medium (`voicecheck.py`) |
| `perf-run.json` | one run: medium and low lesson turns, the math check, Play It Back (`perfrun.py`) |
| `mathcheck.py`, `evidencecheck.py`, `hintcases.py` | the math check's 20 written and 12 hint cases |

The `perf-run.json` math check printed 20 of 20 and 12 of 12. In `perf-run.json`,
`check_seconds` starts after the first sentence was spoken, so it understates the
check; the queue measurement that follows replaces it. Play It Back was tested on
generated melodies only, not on real singing or instruments.

The scripts expect a working folder of their own (`~/bede-session-bench`) holding
the Python environment and the voice files. `mathcheck.py` reads the other two
math files from its own folder. Server logs are not kept: they held local paths.

The scripts are kept as they ran. `perfrun.py` sets `quick_replies`, the field
now called `deeper_replies` (inverted), so it needs that change before a rerun.
