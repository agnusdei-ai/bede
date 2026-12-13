# Local model check, 2026-12-13 21:52 UTC

Machine: {'os': 'macOS-26.7.1-arm64-arm-64bit', 'machine': 'arm64', 'chip': 'Apple M4 Pro', 'memory_gb': 48}. Ollama 0.40.22.

Measurements only; read the replies in the JSON report before deciding anything. 'Cut? YES' means the model read fewer tokens than Bede's first turn holds.

| Model | Case | Prompt tokens read | Cut? | Load s | First word s | Prompt tok/s | Reply tok/s | Follow-up first word s | In GPU | Ends on ? | Tools |
|---|---|---|---|---|---|---|---|---|---|---|---|
| inkling-2-mini | grade3-math-en | 25581 | no | 7.06 | 60.67 | 525.6 | 41.3 | 4.66 | 100% | True | — |
| inkling-2-mini | grade4-morning-es | 27199 | no | 7.12 | 65.05 | 524.0 | 36.7 | 3.27 | 100% | True | — |
| inkling-2-mini | gradeK-language-en | 26041 | no | 7.33 | 59.95 | 527.0 | 35.2 | 5.72 | 100% | False | — |
