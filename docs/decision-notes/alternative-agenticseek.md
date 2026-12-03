# AgenticSeek decision note

- Canonical source: `https://github.com/Fosowl/agenticSeek`; GitHub API identifies public, active repository, default branch `main`; reviewed 2026-10-05.
- Domain: local-first/autonomous assistant reference with browser, coding, planning, and agent routing features.
- Decision fit: study it for agent decomposition, local model/provider configuration, and multi-step task UX; compare those patterns against LocalQwenAgent's explicit approval, backup, and path-scope policies.
- Architecture/operations evidence: README describes a Python application plus Docker Compose services including SearXNG and Redis; it documents local provider options and a Python 3.10 setup recommendation. Local does not mean dependency-free.
- Constraints: GitHub API reports GPL-3.0. Treat as architectural reference only unless license compatibility is reviewed. README documents experimental/known limitations; independently verify security boundaries before adopting any autonomous action pattern.
- Do not infer: marketing statements about cost/privacy do not establish this installation's hardware needs or that every feature is offline.
