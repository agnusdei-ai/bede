# Local model check, 2026-12-13 20:39 UTC

Machine: {'os': 'macOS-26.7.1-arm64-arm-64bit', 'machine': 'arm64', 'chip': 'Apple M4 Pro', 'memory_gb': 48}. Ollama 0.40.22.

Measurements only; read the replies in the JSON report before deciding anything. 'Cut? YES' means the model read fewer tokens than Bede's first turn holds.

| Model | Case | Prompt tokens read | Cut? | Load s | First word s | Prompt tok/s | Reply tok/s | Follow-up first word s | In GPU | Ends on ? | Tools |
|---|---|---|---|---|---|---|---|---|---|---|---|
| gpt-oss:20b | grade3-math-en | 18796 | no | 5.57 | 38.23 | 695.0 | 50.4 | 5.82 | 100% | False | request_narration |
| gpt-oss:20b | grade4-morning-es | 20470 | no | 1.1 | None | 674.9 | 49.6 | 9.23 | 100% | False | — |
| gpt-oss:20b | gradeK-language-en | 19208 | no | 1.1 | 36.6 | 690.4 | 50.2 | 6.86 | 100% | True | — |
| gpt-oss:20b | grade4-saints-catholic-en | 25164 | no | 1.1 | 45.25 | 632.7 | 48.0 | 10.57 | 100% | True | — |
