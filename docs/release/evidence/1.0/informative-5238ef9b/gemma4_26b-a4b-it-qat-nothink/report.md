# Local model check, 2026-12-13 20:22 UTC

Machine: {'os': 'macOS-26.7.1-arm64-arm-64bit', 'machine': 'arm64', 'chip': 'Apple M4 Pro', 'memory_gb': 48}. Ollama 0.40.22.

Measurements only; read the replies in the JSON report before deciding anything. 'Cut? YES' means the model read fewer tokens than Bede's first turn holds.

| Model | Case | Prompt tokens read | Cut? | Load s | First word s | Prompt tok/s | Reply tok/s | Follow-up first word s | In GPU | Ends on ? | Tools |
|---|---|---|---|---|---|---|---|---|---|---|---|
| gemma4:26b-a4b-it-qat | grade3-math-en | 22758 | no | 5.58 | 45.12 | 577.0 | 59.2 | 0.41 | 100% | True | — |
| gemma4:26b-a4b-it-qat | grade4-morning-es | 24252 | no | 1.62 | 44.05 | 573.3 | 57.7 | 0.52 | 100% | True | — |
| gemma4:26b-a4b-it-qat | gradeK-language-en | 23192 | no | 1.61 | 41.92 | 577.2 | 59.1 | 0.37 | 100% | True | — |
