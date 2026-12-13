# Local model check, 2026-12-13 19:35 UTC

Machine: {'os': 'macOS-26.7.1-arm64-arm-64bit', 'machine': 'arm64', 'chip': 'Apple M4 Pro', 'memory_gb': 48}. Ollama 0.40.22.

Measurements only; read the replies in the JSON report before deciding anything. 'Cut? YES' means the model read fewer tokens than Bede's first turn holds.

| Model | Case | Prompt tokens read | Cut? | Load s | First word s | Prompt tok/s | Reply tok/s | Follow-up first word s | In GPU | Ends on ? | Tools |
|---|---|---|---|---|---|---|---|---|---|---|---|
| gemma4:e2b-it-qat | grade3-math-en | 22756 | no | 1.05 | 14.61 | 2545.5 | 87.2 | 4.24 | 100% | True | — |
| gemma4:e2b-it-qat | grade4-morning-es | 24250 | no | 1.08 | 13.94 | 2668.0 | 85.3 | 5.47 | 100% | True | — |
| gemma4:e2b-it-qat | gradeK-language-en | 23190 | no | 1.07 | 9.72 | 2715.6 | 88.1 | 2.75 | 100% | True | — |
