# OpenVoice decision note

- Canonical source: `https://github.com/myshell-ai/OpenVoice`; GitHub API identifies public Python repository, default branch `main`; reviewed 2026-10-05.
- Domain: text-to-speech and reference-voice tone/style cloning. README distinguishes V1 and V2 capabilities and states MIT licensing for both.
- Decision fit: evaluate for a local speech-generation feature when supported languages, voice quality, latency, model size, and GPU/CPU budgets match the product.
- Evidence: `README.md` links the paper and usage guide (`docs/USAGE.md`); V2's README language list is English, Spanish, French, Chinese, Japanese, and Korean.
- Constraints: do not promise Turkish support from this README. Voice cloning requires explicit speaker consent, provenance, and safeguards against impersonation; check model weights and dependency licenses separately from repository code.
- Evidence freshness: README and GitHub metadata reviewed 2026-10-05; benchmark on target hardware before selecting.
