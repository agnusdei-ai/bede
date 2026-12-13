# Local model check, 2026-12-13 20:43 UTC

Machine: {'os': 'macOS-26.7.1-arm64-arm-64bit', 'machine': 'arm64', 'chip': 'Apple M4 Pro', 'memory_gb': 48}. Ollama 0.40.22.

Measurements only; read the replies in the JSON report before deciding anything. 'Cut? YES' means the model read fewer tokens than Bede's first turn holds.

| Model | Case | Prompt tokens read | Cut? | Load s | First word s | Prompt tok/s | Reply tok/s | Follow-up first word s | In GPU | Ends on ? | Tools |
|---|---|---|---|---|---|---|---|---|---|---|---|
| gemma4:12b | grade3-math-en | 22758 | no | 1.11 | 2.32 | 357518.9 | 38.6 | 0.7 | 100% | True | — |
| gemma4:12b | grade4-morning-es | 24252 | no | 2.33 | 3.57 | 442900.9 | 41.5 | 0.86 | 100% | True | — |
| gemma4:12b | gradeK-language-en | 23192 | no | 2.46 | 93.29 | 255.6 | 36.0 | 0.89 | 100% | True | — |
