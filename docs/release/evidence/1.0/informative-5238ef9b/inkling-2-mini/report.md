# Local model check, 2026-12-13 21:48 UTC

Machine: {'os': 'macOS-26.7.1-arm64-arm-64bit', 'machine': 'arm64', 'chip': 'Apple M4 Pro', 'memory_gb': 48}. Ollama 0.40.22.

Measurements only; read the replies in the JSON report before deciding anything. 'Cut? YES' means the model read fewer tokens than Bede's first turn holds.

| Model | Case | Prompt tokens read | Cut? | Load s | First word s | Prompt tok/s | Reply tok/s | Follow-up first word s | In GPU | Ends on ? | Tools |
|---|---|---|---|---|---|---|---|---|---|---|---|
| inkling-2-mini | grade3-math-en | 25583 | no | 4.41 | 73.42 | 494.2 | 24.8 | None | 100% | True | — |
| inkling-2-mini | grade4-morning-es | 27201 | no | 6.87 | None | 499.1 | 40.0 | None | 100% | False | — |
| inkling-2-mini | gradeK-language-en | 26043 | no | 7.2 | None | 507.5 | 45.7 | None | 100% | False | — |
