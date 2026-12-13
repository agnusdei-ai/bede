# Local model check, 2026-12-13 20:20 UTC

Machine: {'os': 'macOS-26.7.1-arm64-arm-64bit', 'machine': 'arm64', 'chip': 'Apple M4 Pro', 'memory_gb': 48}. Ollama 0.40.22.

Measurements only; read the replies in the JSON report before deciding anything. 'Cut? YES' means the model read fewer tokens than Bede's first turn holds.

| Model | Case | Prompt tokens read | Cut? | Load s | First word s | Prompt tok/s | Reply tok/s | Follow-up first word s | In GPU | Ends on ? | Tools |
|---|---|---|---|---|---|---|---|---|---|---|---|
| gpt-oss:20b | grade3-math-en | 18796 | no | 1.29 | 35.25 | 685.5 | 50.2 | 6.04 | 100% | True | — |
| gpt-oss:20b | grade4-morning-es | 20237 | no | 1.1 | 34.13 | 660.4 | 49.8 | 3.65 | 100% | True | — |
| gpt-oss:20b | gradeK-language-en | 19208 | no | 1.1 | 36.65 | 685.1 | 50.2 | 2.39 | 100% | True | — |
