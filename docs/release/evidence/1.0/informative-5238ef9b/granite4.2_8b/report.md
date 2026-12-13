# Local model check, 2026-12-13 20:48 UTC

Machine: {'os': 'macOS-26.7.1-arm64-arm-64bit', 'machine': 'arm64', 'chip': 'Apple M4 Pro', 'memory_gb': 48}. Ollama 0.40.22.

Measurements only; read the replies in the JSON report before deciding anything. 'Cut? YES' means the model read fewer tokens than Bede's first turn holds.

| Model | Case | Prompt tokens read | Cut? | Load s | First word s | Prompt tok/s | Reply tok/s | Follow-up first word s | In GPU | Ends on ? | Tools |
|---|---|---|---|---|---|---|---|---|---|---|---|
| granite4.2:8b | grade3-math-en | 23149 | no | 1.02 | None | 235.4 | 25.5 | 19.11 | 100% | False | — |
| granite4.2:8b | grade4-morning-es | 24765 | no | 0.8 | None | 226.1 | 24.6 | None | 100% | False | — |
| granite4.2:8b | gradeK-language-en | 23565 | no | 0.8 | None | 233.3 | 23.7 | None | 100% | False | — |
