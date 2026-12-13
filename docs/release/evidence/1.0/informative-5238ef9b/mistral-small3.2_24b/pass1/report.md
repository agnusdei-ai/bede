# Local model check, 2026-12-13 18:03 UTC

Machine: {'os': 'macOS-26.7.1-arm64-arm-64bit', 'machine': 'arm64', 'chip': 'Apple M4 Pro', 'memory_gb': 48}. Ollama 0.40.22.

Measurements only; read the replies in the JSON report before deciding anything. 'Cut? YES' means the model read fewer tokens than Bede's first turn holds.

| Model | Case | Prompt tokens read | Cut? | Load s | First word s | Prompt tok/s | Reply tok/s | Follow-up first word s | In GPU | Ends on ? | Tools |
|---|---|---|---|---|---|---|---|---|---|---|---|
| mistral-small3.2:24b | grade3-math-en | 22228 | no | 2.04 | 190.89 | 117.7 | 14.0 | 123.55 | 100% | True | — |
| mistral-small3.2:24b | grade4-morning-es | 23785 | no | 3.43 | 210.11 | 115.1 | 13.7 | 128.61 | 100% | True | — |
| mistral-small3.2:24b | gradeK-language-en | 22687 | no | 4.69 | 204.58 | 113.5 | 13.4 | 127.16 | 100% | True | — |
