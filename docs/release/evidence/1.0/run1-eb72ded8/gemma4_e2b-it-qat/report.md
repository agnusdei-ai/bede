# Local model check, 2026-12-13 22:02 UTC

Machine: {'os': 'macOS-26.7.1-arm64-arm-64bit', 'machine': 'arm64', 'chip': 'Apple M4 Pro', 'memory_gb': 48}. Ollama 0.40.22.

Measurements only; read the replies in the JSON report before deciding anything. 'Cut? YES' means the model read fewer tokens than Bede's first turn holds.

| Model | Case | Prompt tokens read | Cut? | Load s | First word s | Prompt tok/s | Reply tok/s | Follow-up first word s | In GPU | Ends on ? | Tools |
|---|---|---|---|---|---|---|---|---|---|---|---|
| gemma4:e2b-it-qat | grade3-math-en | 22756 | no | 6.02 | 14.43 | 2738.7 | 86.6 | 0.16 | 100% | False | — |
| gemma4:e2b-it-qat | grade4-morning-es | 24491 | no | 0.81 | None | 2596.3 | 83.3 | None | 100% | False | — |
| gemma4:e2b-it-qat | gradeK-language-en | 23190 | no | 0.81 | 12.91 | 2677.8 | 85.0 | 2.23 | 100% | False | — |
| gemma4:e2b-it-qat | grade4-saints-catholic-en | 29240 | no | 0.81 | None | 2406.5 | 80.1 | 0.18 | 100% | False | — |
