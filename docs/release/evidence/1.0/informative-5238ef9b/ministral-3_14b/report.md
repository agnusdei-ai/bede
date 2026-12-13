# Local model check, 2026-12-13 19:40 UTC

Machine: {'os': 'macOS-26.7.1-arm64-arm-64bit', 'machine': 'arm64', 'chip': 'Apple M4 Pro', 'memory_gb': 48}. Ollama 0.40.22.

Measurements only; read the replies in the JSON report before deciding anything. 'Cut? YES' means the model read fewer tokens than Bede's first turn holds.

| Model | Case | Prompt tokens read | Cut? | Load s | First word s | Prompt tok/s | Reply tok/s | Follow-up first word s | In GPU | Ends on ? | Tools |
|---|---|---|---|---|---|---|---|---|---|---|---|
| ministral-3:14b | grade3-math-en | 22229 | no | 1.28 | 121.85 | 184.5 | 20.3 | 83.34 | 100% | True | — |
| ministral-3:14b | grade4-morning-es | 23786 | no | 1.38 | 133.24 | 180.5 | 20.0 | 85.7 | 100% | True | — |
| ministral-3:14b | gradeK-language-en | 22688 | no | 1.35 | 125.53 | 182.9 | 20.0 | 83.95 | 100% | True | — |
