# Local model check, 2026-12-13 18:29 UTC

Machine: {'os': 'macOS-26.7.1-arm64-arm-64bit', 'machine': 'arm64', 'chip': 'Apple M4 Pro', 'memory_gb': 48}. Ollama 0.40.22.

Measurements only; read the replies in the JSON report before deciding anything. 'Cut? YES' means the model read fewer tokens than Bede's first turn holds.

| Model | Case | Prompt tokens read | Cut? | Load s | First word s | Prompt tok/s | Reply tok/s | Follow-up first word s | In GPU | Ends on ? | Tools |
|---|---|---|---|---|---|---|---|---|---|---|---|
| ministral-3:3b | grade3-math-en | 22229 | no | 5.18 | 48.89 | 510.0 | 46.6 | 33.59 | 100% | True | — |
| ministral-3:3b | grade4-morning-es | 23786 | no | 1.08 | 51.42 | 473.8 | 46.4 | 35.37 | 100% | True | — |
| ministral-3:3b | gradeK-language-en | 22688 | no | 1.07 | 47.1 | 494.2 | 48.3 | 33.59 | 100% | True | — |
