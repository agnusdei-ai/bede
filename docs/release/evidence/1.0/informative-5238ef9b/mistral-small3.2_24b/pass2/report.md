# Local model check, 2026-12-13 18:34 UTC

Machine: {'os': 'macOS-26.7.1-arm64-arm-64bit', 'machine': 'arm64', 'chip': 'Apple M4 Pro', 'memory_gb': 48}. Ollama 0.40.22.

Measurements only; read the replies in the JSON report before deciding anything. 'Cut? YES' means the model read fewer tokens than Bede's first turn holds.

| Model | Case | Prompt tokens read | Cut? | Load s | First word s | Prompt tok/s | Reply tok/s | Follow-up first word s | In GPU | Ends on ? | Tools |
|---|---|---|---|---|---|---|---|---|---|---|---|
| mistral-small3.2:24b | grade3-math-en | 22228 | no | 1.79 | 193.51 | 116.0 | 14.3 | 125.52 | 100% | True | — |
| mistral-small3.2:24b | grade4-morning-es | 23785 | no | 1.89 | 210.47 | 114.1 | 13.7 | 129.18 | 100% | True | — |
| mistral-small3.2:24b | gradeK-language-en | 22687 | no | 1.89 | 198.95 | 115.2 | 13.9 | 126.85 | 100% | True | — |
