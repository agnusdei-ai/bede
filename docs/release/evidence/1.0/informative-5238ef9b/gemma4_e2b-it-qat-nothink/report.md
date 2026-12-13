# Local model check, 2026-12-13 20:24 UTC

Machine: {'os': 'macOS-26.7.1-arm64-arm-64bit', 'machine': 'arm64', 'chip': 'Apple M4 Pro', 'memory_gb': 48}. Ollama 0.40.22.

Measurements only; read the replies in the JSON report before deciding anything. 'Cut? YES' means the model read fewer tokens than Bede's first turn holds.

| Model | Case | Prompt tokens read | Cut? | Load s | First word s | Prompt tok/s | Reply tok/s | Follow-up first word s | In GPU | Ends on ? | Tools |
|---|---|---|---|---|---|---|---|---|---|---|---|
| gemma4:e2b-it-qat | grade3-math-en | 22754 | no | 1.32 | 9.76 | 2741.3 | 87.3 | 0.16 | 100% | True | — |
| gemma4:e2b-it-qat | grade4-morning-es | 24248 | no | 1.07 | 10.41 | 2634.7 | 84.7 | 0.15 | 100% | True | — |
| gemma4:e2b-it-qat | gradeK-language-en | 23188 | no | 1.07 | 9.78 | 2700.3 | 86.0 | 0.14 | 100% | True | — |
