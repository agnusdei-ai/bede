# Local model benchmarks for Bede 1.0 (2026-12-13)

One Mac mini (Apple M4 Pro, 48 GB, macOS 26.7.1), Ollama 0.40.22, context 32768, one request at a time.
These are measurements on one machine, mostly one pass each. They are not a general ranking of the models,
and no 32 GB or smaller Mac was tested. Only the `eb72ded8` rows are official Run 1 results.

## Speed by model

Medians. "Prompt tok/s" and first-turn "first word" use only first turns that read the prompt from cold.
Brackets give how many turns showed any first word; replies with nothing visible have none.

| Model | Set | Reasoning | Prompt tok/s | Reply tok/s | First turn: first word s | Follow-up: first word s | Memory GB |
|---|---|---|---|---|---|---|---|
| `gemma4:26b-a4b-it-qat` | Run 1, `eb72ded8` (official) | default | 576 | 57.7 | - (0 of 4) | - (0 of 4) | 1.0 |
| `gemma4:e2b-it-qat` | Run 1, `eb72ded8` (official) | default | 2637 | 84.2 | 13.7 (2 of 4) | 0.2 (3 of 4) | 0.4 |
| `gpt-oss:20b` | Run 1, `eb72ded8` (official) | default | 683 | 49.9 | 38.2 (3 of 4) | 8.0 (4 of 4) | 12.9 |
| `gemma4:12b` | `5238ef9b` (informative) | default | 254 | 38.8 | - (0 of 3) | - (0 of 3) | 10.4 |
| `gemma4:12b` | `5238ef9b` (informative) | off | 256 | 37.3 | 93.3 (1 of 1) | 0.9 (3 of 3) | 9.4 |
| `gemma4:26b-a4b-it-qat` | `5238ef9b` (informative) | default | 573 | 57.8 | - (0 of 3) | - (0 of 3) | 1.0 |
| `gemma4:26b-a4b-it-qat` | `5238ef9b` (informative) | off | 577 | 59.0 | 44.0 (3 of 3) | 0.4 (3 of 3) | 1.0 |
| `gemma4:e2b-it-qat` | `5238ef9b` (informative) | default | 2668 | 86.7 | 13.9 (3 of 3) | 4.2 (3 of 3) | 0.4 |
| `gemma4:e2b-it-qat` | `5238ef9b` (informative) | off | 2700 | 86.6 | 9.8 (3 of 3) | 0.1 (3 of 3) | 0.4 |
| `gpt-oss:20b` | `5238ef9b` (informative) | default | 685 | 50.2 | 35.2 (3 of 3) | 3.6 (3 of 3) | 12.9 |
| `granite4.2:8b` | `5238ef9b` (informative) | default | 233 | 24.6 | - (0 of 3) | 19.1 (1 of 3) | 10.4 |
| `granite4.2:8b` | `5238ef9b` (informative) | off | 235 | 25.6 | 101.3 (3 of 3) | 0.3 (3 of 3) | 10.4 |
| `inkling-2-mini` | `5238ef9b` (informative) | default | 499 | 43.8 | 73.4 (1 of 3) | - (0 of 3) | 24.6 |
| `inkling-2-mini` | `5238ef9b` (informative) | off | 526 | 36.0 | 60.7 (3 of 3) | 4.7 (3 of 3) | 24.4 |
| `ministral-3:14b` | `5238ef9b` (informative) | default | 183 | 20.1 | 125.5 (3 of 3) | 84.0 (3 of 3) | 6.5 |
| `ministral-3:3b` | `5238ef9b` (informative) | default | 494 | 47.2 | 48.9 (3 of 3) | 33.6 (3 of 3) | 4.3 |
| `qwen3.8:27b` | Qwen (informative) | default | 117 | 24.9 | 234.4 (3 of 4) | 9.9 (2 of 4) | 21.1 |
| `qwen3.8:27b` | Qwen (informative) | off | 117 | 23.4 | 220.9 (1 of 1) | 0.8 (3 of 3) | 20.7 |

"Memory GB" is what Ollama reported for the loaded model. The figures for the two `gemma4` QAT models (0.4 and
1.0 GB) are smaller than such models can be and should not be used to size a machine.

## KV cache size

Read from the llama.cpp load lines at 32768 context. A dash or a missing model means the server did not log it
(models run on the MLX engine log prefix-cache hits instead).

| Model | KV buffers (MiB, cells, layers) | Total MiB |
|---|---|---|
| `gemma4:26b-a4b-it-qat` | 640 (32768, 5); 400 (2048, 25) | 1040 |
| `gemma4:e2b-it-qat` | 192 (32768, 3); 18 (1536, 12) | 210 |
| `gpt-oss:20b` | 768 (32768, 12); 30 (1280, 12) | 798 |
| `granite4.2:8b` | 5120 (32768, 40) | 5120 |
| `ministral-3:14b` | 5120 (32768, 40) | 5120 |
| `ministral-3:3b` | 3328 (32768, 26) | 3328 |
| `mistral-small3.2:24b` | 5120 (32768, 40) | 5120 |

## Prompt cache reuse

Counted from the server logs across every test that ran that day (benchmarks, tool tests, sessions), each line
credited to the most recently loaded model, so treat the counts as approximate. They are not comparable between
models, which got different numbers of requests.

| Model | Forced full re-reads | Slot reuse by common prefix | Cache hits (share of prompt reused, median) | Cache misses | Speculative acceptance, median |
|---|---|---|---|---|---|
| `gemma4:12b` | - | - | 44 (100%) | 14 | 0.58 |
| `gemma4:26b-a4b-it-qat` | 3 | 36 | - | - | - |
| `gemma4:e2b-it-qat` | 15 | 56 | - | - | - |
| `gpt-oss:20b` | 25 | 371 | - | - | - |
| `granite4.2:8b` | 0 | 28 | - | - | - |
| `inkling-2-mini` | - | - | 35 (100%) | 7 | 0.49 |
| `ministral-3:14b` | 0 | 3 | - | - | - |
| `ministral-3:3b` | 0 | 3 | - | - | - |
| `mistral-small3.2:24b` | 0 | 6 | - | - | - |
| `qwen3.8:27b` | - | - | 43 (100%) | 13 | 0.70 |

- "Forced full re-reads" is llama.cpp logging that it could not reuse the cached prompt and processed all of it
  again (its message points at sliding-window or hybrid memory). This is a likely reason for some slow follow-up
  turns; it was not isolated by a controlled test.
- "Slot reuse by common prefix" means the server picked a slot with a matching start; it does not show how many
  tokens were actually reused.

## Every measured turn

"cached" marks a prompt rate that reflects reused tokens rather than reading speed.

### Run 1, `eb72ded8` (official)

| Model | Reasoning | Case | Turn | Prompt tokens | Prompt tok/s | Reply tok/s | First word s | Total s | Memory GB |
|---|---|---|---|---|---|---|---|---|---|
| `gemma4:26b-a4b-it-qat` | default | grade3-math-en | first | 22756 | 580.4 | 58.1 | - | 54.29 | 1.0 |
| `gemma4:26b-a4b-it-qat` | default | grade3-math-en | follow-up | 22786 | cached | 58.2 | - | 8.89 | 1.0 |
| `gemma4:26b-a4b-it-qat` | default | grade4-morning-es | first | 24491 | 571.3 | 57.3 | - | 53.04 | 1.0 |
| `gemma4:26b-a4b-it-qat` | default | grade4-morning-es | follow-up | 24515 | cached | 57.5 | - | 8.97 | 1.0 |
| `gemma4:26b-a4b-it-qat` | default | gradeK-language-en | first | 23190 | 584.0 | 57.9 | - | 49.78 | 1.0 |
| `gemma4:26b-a4b-it-qat` | default | gradeK-language-en | follow-up | 23206 | cached | 57.9 | - | 8.88 | 1.0 |
| `gemma4:26b-a4b-it-qat` | default | grade4-saints-catholic-en | first | 29240 | 537.5 | 55.0 | - | 64.95 | 1.0 |
| `gemma4:26b-a4b-it-qat` | default | grade4-saints-catholic-en | follow-up | 29261 | cached | 55.1 | - | 9.40 | 1.0 |
| `gemma4:e2b-it-qat` | default | grade3-math-en | first | 22756 | 2738.7 | 86.6 | 14.43 | 15.45 | 0.4 |
| `gemma4:e2b-it-qat` | default | grade3-math-en | follow-up | 22873 | cached | 86.4 | 0.16 | 1.63 | 0.4 |
| `gemma4:e2b-it-qat` | default | grade4-morning-es | first | 24491 | 2596.3 | 83.3 | - | 16.34 | 0.4 |
| `gemma4:e2b-it-qat` | default | grade4-morning-es | follow-up | 24515 | cached | 83.2 | - | 6.17 | 0.4 |
| `gemma4:e2b-it-qat` | default | gradeK-language-en | first | 23190 | 2677.8 | 85.0 | 12.91 | 13.42 | 0.4 |
| `gemma4:e2b-it-qat` | default | gradeK-language-en | follow-up | 23248 | cached | 85.1 | 2.23 | 2.92 | 0.4 |
| `gemma4:e2b-it-qat` | default | grade4-saints-catholic-en | first | 29240 | 2406.5 | 80.1 | - | 19.31 | 0.4 |
| `gemma4:e2b-it-qat` | default | grade4-saints-catholic-en | follow-up | 29261 | cached | 80.6 | 0.18 | 1.51 | 0.4 |
| `gpt-oss:20b` | default | grade3-math-en | first | 18796 | 695.0 | 50.4 | 38.23 | 38.23 | 12.9 |
| `gpt-oss:20b` | default | grade3-math-en | follow-up | 18824 | cached | 50.4 | 5.82 | 6.16 | 12.9 |
| `gpt-oss:20b` | default | grade4-morning-es | first | 20470 | 674.9 | 49.6 | - | 41.65 | 12.9 |
| `gpt-oss:20b` | default | grade4-morning-es | follow-up | 20494 | cached | 49.3 | 9.23 | 10.46 | 12.9 |
| `gpt-oss:20b` | default | gradeK-language-en | first | 19208 | 690.4 | 50.2 | 36.60 | 36.88 | 12.9 |
| `gpt-oss:20b` | default | gradeK-language-en | follow-up | 19237 | cached | 50.3 | 6.86 | 6.86 | 12.9 |
| `gpt-oss:20b` | default | grade4-saints-catholic-en | first | 25164 | 632.7 | 48.0 | 45.25 | 46.63 | 12.9 |
| `gpt-oss:20b` | default | grade4-saints-catholic-en | follow-up | 25250 | cached | 47.9 | 10.57 | 10.57 | 12.9 |

### `5238ef9b` (informative)

| Model | Reasoning | Case | Turn | Prompt tokens | Prompt tok/s | Reply tok/s | First word s | Total s | Memory GB |
|---|---|---|---|---|---|---|---|---|---|
| `gemma4:12b` | default | grade3-math-en | first | 22756 | 254.4 | 40.0 | - | 103.89 | 10.4 |
| `gemma4:12b` | default | grade3-math-en | follow-up | 22786 | cached | 37.6 | - | 13.64 | 10.4 |
| `gemma4:12b` | default | grade4-morning-es | first | 24250 | 254.0 | 39.9 | - | 111.03 | 10.4 |
| `gemma4:12b` | default | grade4-morning-es | follow-up | 24274 | cached | 36.7 | - | 13.94 | 10.4 |
| `gemma4:12b` | default | gradeK-language-en | first | 23190 | 256.7 | 42.4 | - | 105.15 | 10.4 |
| `gemma4:12b` | default | gradeK-language-en | follow-up | 23206 | cached | 37.5 | - | 13.50 | 10.4 |
| `gemma4:12b` | off | grade3-math-en | first | 22758 | cached | 38.6 | 2.32 | 4.22 | 9.4 |
| `gemma4:12b` | off | grade3-math-en | follow-up | 22863 | cached | 38.6 | 0.70 | 1.67 | 9.4 |
| `gemma4:12b` | off | grade4-morning-es | first | 24252 | cached | 41.5 | 3.57 | 6.49 | 9.4 |
| `gemma4:12b` | off | grade4-morning-es | follow-up | 24399 | cached | 35.6 | 0.86 | 4.27 | 9.4 |
| `gemma4:12b` | off | gradeK-language-en | first | 23192 | 255.6 | 36.0 | 93.29 | 96.99 | 10.1 |
| `gemma4:12b` | off | gradeK-language-en | follow-up | 23343 | cached | 35.8 | 0.89 | 2.63 | 10.1 |
| `gemma4:26b-a4b-it-qat` | default | grade3-math-en | first | 22756 | 578.3 | 59.8 | - | 49.62 | 1.0 |
| `gemma4:26b-a4b-it-qat` | default | grade3-math-en | follow-up | 22786 | cached | 59.7 | - | 8.69 | 1.0 |
| `gemma4:26b-a4b-it-qat` | default | grade4-morning-es | first | 24250 | 568.3 | 57.3 | - | 53.13 | 1.0 |
| `gemma4:26b-a4b-it-qat` | default | grade4-morning-es | follow-up | 24274 | cached | 57.5 | - | 8.98 | 1.0 |
| `gemma4:26b-a4b-it-qat` | default | gradeK-language-en | first | 23190 | 572.9 | 57.8 | - | 50.86 | 1.0 |
| `gemma4:26b-a4b-it-qat` | default | gradeK-language-en | follow-up | 23206 | cached | 57.9 | - | 9.06 | 1.0 |
| `gemma4:26b-a4b-it-qat` | off | grade3-math-en | first | 22758 | 577.0 | 59.2 | 45.12 | 45.92 | 1.0 |
| `gemma4:26b-a4b-it-qat` | off | grade3-math-en | follow-up | 22833 | cached | 58.8 | 0.41 | 1.72 | 1.0 |
| `gemma4:26b-a4b-it-qat` | off | grade4-morning-es | first | 24252 | 573.3 | 57.7 | 44.05 | 45.70 | 1.0 |
| `gemma4:26b-a4b-it-qat` | off | grade4-morning-es | follow-up | 24369 | cached | 57.9 | 0.52 | 2.23 | 1.0 |
| `gemma4:26b-a4b-it-qat` | off | gradeK-language-en | first | 23192 | 577.2 | 59.1 | 41.92 | 42.67 | 1.0 |
| `gemma4:26b-a4b-it-qat` | off | gradeK-language-en | follow-up | 23250 | cached | 59.3 | 0.37 | 1.11 | 1.0 |
| `gemma4:e2b-it-qat` | default | grade3-math-en | first | 22756 | 2545.5 | 87.2 | 14.61 | 15.07 | 0.4 |
| `gemma4:e2b-it-qat` | default | grade3-math-en | follow-up | 22825 | cached | 86.9 | 4.24 | 4.96 | 0.4 |
| `gemma4:e2b-it-qat` | default | grade4-morning-es | first | 24250 | 2668.0 | 85.3 | 13.94 | 16.04 | 0.4 |
| `gemma4:e2b-it-qat` | default | grade4-morning-es | follow-up | 24450 | cached | 84.9 | 5.47 | 6.15 | 0.4 |
| `gemma4:e2b-it-qat` | default | gradeK-language-en | first | 23190 | 2715.6 | 88.1 | 9.72 | 10.21 | 0.4 |
| `gemma4:e2b-it-qat` | default | gradeK-language-en | follow-up | 23247 | cached | 86.5 | 2.75 | 3.28 | 0.4 |
| `gemma4:e2b-it-qat` | off | grade3-math-en | first | 22754 | 2741.3 | 87.3 | 9.76 | 10.33 | 0.4 |
| `gemma4:e2b-it-qat` | off | grade3-math-en | follow-up | 22832 | cached | 87.2 | 0.16 | 0.79 | 0.4 |
| `gemma4:e2b-it-qat` | off | grade4-morning-es | first | 24248 | 2634.7 | 84.7 | 10.41 | 11.53 | 0.4 |
| `gemma4:e2b-it-qat` | off | grade4-morning-es | follow-up | 24365 | cached | 86.2 | 0.15 | 0.53 | 0.4 |
| `gemma4:e2b-it-qat` | off | gradeK-language-en | first | 23188 | 2700.3 | 86.0 | 9.78 | 10.42 | 0.4 |
| `gemma4:e2b-it-qat` | off | gradeK-language-en | follow-up | 23257 | cached | 86.9 | 0.14 | 0.55 | 0.4 |
| `gpt-oss:20b` | default | grade3-math-en | first | 18796 | 685.5 | 50.2 | 35.25 | 36.55 | 12.9 |
| `gpt-oss:20b` | default | grade3-math-en | follow-up | 18888 | cached | 50.4 | 6.04 | 6.92 | 12.9 |
| `gpt-oss:20b` | default | grade4-morning-es | first | 20237 | 660.4 | 49.8 | 34.13 | 36.91 | 12.9 |
| `gpt-oss:20b` | default | grade4-morning-es | follow-up | 20398 | cached | 49.9 | 3.65 | 4.73 | 12.9 |
| `gpt-oss:20b` | default | gradeK-language-en | first | 19208 | 685.1 | 50.2 | 36.65 | 37.11 | 12.9 |
| `gpt-oss:20b` | default | gradeK-language-en | follow-up | 19246 | cached | 50.6 | 2.39 | 2.77 | 12.9 |
| `granite4.2:8b` | default | grade3-math-en | first | 23149 | 235.4 | 25.5 | - | 119.06 | 10.4 |
| `granite4.2:8b` | default | grade3-math-en | follow-up | 23179 | cached | 25.5 | 19.11 | 19.86 | 10.4 |
| `granite4.2:8b` | default | grade4-morning-es | first | 24765 | 226.1 | 24.6 | - | 130.67 | 10.4 |
| `granite4.2:8b` | default | grade4-morning-es | follow-up | 24795 | cached | 24.7 | - | 20.55 | 10.4 |
| `granite4.2:8b` | default | gradeK-language-en | first | 23565 | 233.3 | 23.7 | - | 122.95 | 10.4 |
| `granite4.2:8b` | default | gradeK-language-en | follow-up | 23583 | cached | 23.4 | - | 21.65 | 10.4 |
| `granite4.2:8b` | off | grade3-math-en | first | 23149 | 235.7 | 25.7 | 99.04 | 101.80 | 10.4 |
| `granite4.2:8b` | off | grade3-math-en | follow-up | 23248 | cached | 25.7 | 2.93 | 2.93 | 10.4 |
| `granite4.2:8b` | off | grade4-morning-es | first | 24765 | 229.7 | 25.4 | 110.35 | 110.35 | 10.4 |
| `granite4.2:8b` | off | grade4-morning-es | follow-up | 24795 | cached | 24.6 | 0.29 | 7.52 | 10.4 |
| `granite4.2:8b` | off | gradeK-language-en | first | 23565 | 234.6 | 25.5 | 101.28 | 104.62 | 10.4 |
| `granite4.2:8b` | off | gradeK-language-en | follow-up | 23666 | cached | 25.6 | 0.28 | 2.08 | 10.4 |
| `inkling-2-mini` | default | grade3-math-en | first | 25583 | 494.2 | 24.8 | 73.42 | 75.45 | 24.6 |
| `inkling-2-mini` | default | grade3-math-en | follow-up | 25689 | cached | 42.5 | - | 14.29 | 24.6 |
| `inkling-2-mini` | default | grade4-morning-es | first | 27201 | 499.1 | 40.0 | - | 73.89 | 24.8 |
| `inkling-2-mini` | default | grade4-morning-es | follow-up | 27225 | cached | 45.2 | - | 12.59 | 24.8 |
| `inkling-2-mini` | default | gradeK-language-en | first | 26043 | 507.5 | 45.7 | - | 69.47 | 24.6 |
| `inkling-2-mini` | default | gradeK-language-en | follow-up | 26057 | cached | 45.0 | - | 14.41 | 24.6 |
| `inkling-2-mini` | off | grade3-math-en | first | 25581 | 525.6 | 41.3 | 60.67 | 62.41 | 24.4 |
| `inkling-2-mini` | off | grade3-math-en | follow-up | 25670 | cached | 38.5 | 4.66 | 6.02 | 24.4 |
| `inkling-2-mini` | off | grade4-morning-es | first | 27199 | 524.0 | 36.7 | 65.05 | 68.69 | 24.6 |
| `inkling-2-mini` | off | grade4-morning-es | follow-up | 27339 | cached | 28.2 | 3.27 | 5.93 | 24.6 |
| `inkling-2-mini` | off | gradeK-language-en | first | 26041 | 527.0 | 35.2 | 59.95 | 61.80 | 24.4 |
| `inkling-2-mini` | off | gradeK-language-en | follow-up | 26114 | cached | 34.3 | 5.72 | 7.01 | 24.4 |
| `ministral-3:14b` | default | grade3-math-en | first | 22229 | 184.5 | 20.3 | 121.85 | 128.11 | 6.5 |
| `ministral-3:14b` | default | grade3-math-en | follow-up | 22377 | cached | 20.5 | 83.34 | 86.31 | 6.5 |
| `ministral-3:14b` | default | grade4-morning-es | first | 23786 | 180.5 | 20.0 | 133.24 | 137.58 | 6.5 |
| `ministral-3:14b` | default | grade4-morning-es | follow-up | 23890 | cached | 19.9 | 85.70 | 90.63 | 6.5 |
| `ministral-3:14b` | default | gradeK-language-en | first | 22688 | 182.9 | 20.0 | 125.53 | 132.48 | 6.5 |
| `ministral-3:14b` | default | gradeK-language-en | follow-up | 22835 | cached | 20.1 | 83.95 | 87.15 | 6.5 |
| `ministral-3:3b` | default | grade3-math-en | first | 22229 | 510.0 | 46.6 | 48.89 | 49.68 | 4.3 |
| `ministral-3:3b` | default | grade3-math-en | follow-up | 22287 | cached | 48.3 | 33.59 | 34.48 | 4.3 |
| `ministral-3:3b` | default | grade4-morning-es | first | 23786 | 473.8 | 46.4 | 51.42 | 53.02 | 4.3 |
| `ministral-3:3b` | default | grade4-morning-es | follow-up | 23877 | cached | 46.6 | 35.37 | 36.74 | 4.3 |
| `ministral-3:3b` | default | gradeK-language-en | first | 22688 | 494.2 | 48.3 | 47.10 | 48.59 | 4.3 |
| `ministral-3:3b` | default | gradeK-language-en | follow-up | 22768 | cached | 47.8 | 33.59 | 34.93 | 4.3 |

### Qwen (informative)

| Model | Reasoning | Case | Turn | Prompt tokens | Prompt tok/s | Reply tok/s | First word s | Total s | Memory GB |
|---|---|---|---|---|---|---|---|---|---|
| `qwen3.8:27b` | default | grade3-math-en | first | 22997 | 117.6 | 22.9 | 210.56 | 216.85 | 20.9 |
| `qwen3.8:27b` | default | grade3-math-en | follow-up | 23163 | cached | 25.2 | - | 21.80 | 20.9 |
| `qwen3.8:27b` | default | grade4-morning-es | first | 24814 | 116.4 | 24.7 | 234.38 | 241.15 | 21.2 |
| `qwen3.8:27b` | default | grade4-morning-es | follow-up | 25003 | cached | 21.8 | 9.01 | 19.44 | 21.2 |
| `qwen3.8:27b` | default | gradeK-language-en | first | 23463 | 117.6 | 25.1 | - | 227.01 | 21.0 |
| `qwen3.8:27b` | default | gradeK-language-en | follow-up | 23483 | cached | 25.0 | 10.85 | 20.43 | 21.0 |
| `qwen3.8:27b` | default | grade4-saints-catholic-en | first | 29661 | 112.4 | 21.3 | 281.01 | 289.27 | 21.6 |
| `qwen3.8:27b` | default | grade4-saints-catholic-en | follow-up | 29796 | cached | 25.4 | - | 21.43 | 21.6 |
| `qwen3.8:27b` | off | grade3-math-en | first | 22999 | cached | 23.5 | 14.90 | 14.90 | 20.7 |
| `qwen3.8:27b` | off | grade3-math-en | follow-up | 23033 | cached | 24.4 | 0.76 | 7.84 | 20.7 |
| `qwen3.8:27b` | off | grade4-morning-es | first | 24576 | 116.7 | 23.3 | 220.88 | 220.88 | 21.0 |
| `qwen3.8:27b` | off | grade4-morning-es | follow-up | 24606 | cached | 23.0 | 0.80 | 10.36 | 21.0 |
| `qwen3.8:27b` | off | gradeK-language-en | first | 23465 | cached | 10.2 | 10.77 | 10.92 | 20.4 |
| `qwen3.8:27b` | off | gradeK-language-en | follow-up | 23487 | cached | 24.8 | 0.55 | 5.61 | 20.4 |

## Not measured

- Concurrent load beyond the session ladder in the release record (its timings are not tokens per second).
- Power, thermals and sustained throughput. KV cache quantization or other server settings: none were changed.
- `qwen3.8:27b` six-tool lesson-opener times: measured, not comparable (see the release record).

The numbers above come from the `report.json` files and filtered server log lines in the folders beside this one.
