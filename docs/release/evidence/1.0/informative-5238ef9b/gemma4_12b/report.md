# Local model check, 2026-12-13 20:29 UTC

Machine: {'os': 'macOS-26.7.1-arm64-arm-64bit', 'machine': 'arm64', 'chip': 'Apple M4 Pro', 'memory_gb': 48}. Ollama 0.40.22.

Measurements only; read the replies in the JSON report before deciding anything. 'Cut? YES' means the model read fewer tokens than Bede's first turn holds.

| Model | Case | Prompt tokens read | Cut? | Load s | First word s | Prompt tok/s | Reply tok/s | Follow-up first word s | In GPU | Ends on ? | Tools |
|---|---|---|---|---|---|---|---|---|---|---|---|
| gemma4:12b | grade3-math-en | 22756 | no | 1.91 | None | 254.4 | 40.0 | None | 100% | False | — |
| gemma4:12b | grade4-morning-es | 24250 | no | 3.0 | None | 254.0 | 39.9 | None | 100% | False | — |
| gemma4:12b | gradeK-language-en | 23190 | no | 3.01 | None | 256.7 | 42.4 | None | 100% | False | — |
