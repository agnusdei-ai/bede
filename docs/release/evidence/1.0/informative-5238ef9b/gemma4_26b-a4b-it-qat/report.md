# Local model check, 2026-12-13 19:29 UTC

Machine: {'os': 'macOS-26.7.1-arm64-arm-64bit', 'machine': 'arm64', 'chip': 'Apple M4 Pro', 'memory_gb': 48}. Ollama 0.40.22.

Measurements only; read the replies in the JSON report before deciding anything. 'Cut? YES' means the model read fewer tokens than Bede's first turn holds.

| Model | Case | Prompt tokens read | Cut? | Load s | First word s | Prompt tok/s | Reply tok/s | Follow-up first word s | In GPU | Ends on ? | Tools |
|---|---|---|---|---|---|---|---|---|---|---|---|
| gemma4:26b-a4b-it-qat | grade3-math-en | 22756 | no | 1.81 | None | 578.3 | 59.8 | None | 100% | False | — |
| gemma4:26b-a4b-it-qat | grade4-morning-es | 24250 | no | 1.63 | None | 568.3 | 57.3 | None | 100% | False | — |
| gemma4:26b-a4b-it-qat | gradeK-language-en | 23190 | no | 1.63 | None | 572.9 | 57.8 | None | 100% | False | — |
