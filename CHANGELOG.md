# Changelog

All notable changes to **DeepPanda AI Next** are documented in this file.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to Semantic Versioning (`vMAJOR.MINOR.PATCH`).

---

## [2.1.9] — 2026-12-16 · `DP-CMG` Native Tokenizer/Brain Upgrade, 5-Stage Device `.EXE` Pipeline & 20/20 Canary Gate

### Added
- **DP-CMG Morpho-AST Tokenizer & Embedding Graft (`tools/graft_morpho_ast_tokenizer.py`, `backend/app/native_brain_core.py`)**: expanded `DeepPandaBrainCore` (`506.01M → 511.25M` params, `12,288` vocab) and `DreamSubcortex` (`22.72M → 24.55M` params, `8,192` vocab, Intel iGPU OpenVINO FP16 IR) with zero-corruption `256` UTF-8 ByteLevel coverage, atomic `<THINK>`, `</THINK>`, `</TOOL_EXEC>`, `<ANSWER>`, `</ANSWER>` control tokens, 10-axis logical reasoning, `confidence` / `avg_entropy_bits` telemetry, and `reasoning_effort="low"|"medium"|"high"` support (`42/42` 100.0% master core eval, `41/42` 97.62% subcortex eval).
- **5-Stage Hardware Discovery → Protocol Analysis → Guarded UI → Bundle → Self-Correcting `.EXE` Pipeline (`backend/app/device_pipeline.py`)**: end-to-end support for 3D printers / Moonraker and **3-DOF Robot Arm / Mini Crane TCP (G-Code + Servo JSON)** with hardware safety interlocks, automatic broken-import self-repair, and isolated `.exe` smoke checks.
- **20-Item Pre-Build Release Canary Gate (`tools/release_canary.py`)**: integrated directly into `Build-DeepPandaSetup.ps1` to validate routing, translation isolation, RAG sanitation, safety interlocks, 4-scenario SFT generation, advisor fallback, and `.exe` packaging (`20/20` green).
- **Adaptive Execution Context Bar & Priority Advisor Cascade (`backend/app/main.py`, `frontend/index.html`, `frontend/app.js`)**: `local` / `sandbox` / `chat-only` execution host selector, `#` attachment & `/` slash-command menus, `gemini-3.5-flash` / `gemini-3.5-flash-lite` priority advisor timeout cascade with local Qwen fallback, follow-up advisor note continuity, and persistent `config.json` / `runtime_state.json`.

### Fixed
- Eliminated `DreamSubcortex` canned-template loops on normal & follow-up chat, enforced isolated translation mode (`disable_rag_on_translation`), cleaned noisy Qdrant chunks, defaulted Windows Ollama URL to `127.0.0.1:11434`, stabilized OpenVINO stale-`.blob` fallback on upgraded vocabulary weights, and fixed `PXE Station` (`9NHP5B91XSTR` v1.0.1.0) Microsoft Store quiet-install exit code 1 (`In Microsoft Store`).

---

## [2.1.8] — 2026-12-15 · Enterprise Port Conflict Hardening & Microsoft Store Add-on Licensing

### Added
- Microsoft Store In-App Purchase (`Windows.Services.Store.StoreContext`) integration alongside 4 Store Add-ons (`dp_monthly`, `dp_1year`, `dp_2year`, `dp_3year_pro`) and dynamic enterprise port conflict avoidance for dual-app / locked corporate endpoints.
- Published `DeepPanda PXE Station v1.0.0-beta` (`pxe-beta-v1.0` · `9NHP5B91XSTR`) with ProxyDHCP `67/4011`, TFTP `69`, HTTP Boot `8095`, WMI/PnP HWID driver matching, and VirtualBox 7.2.14 verification.

---

## [2.1.7] — 2026-12-12 · Masterclass Portal, Localization Polish & MCP Upgrades

### Added
- Zero-server Yandex Disk & GitHub Pages interactive comparison portal, 18-minute EN/TR Live Masterclass release assets, `chrome-devtools-mcp` / `rea-agents` / `duckdb` dependency updates, and readable portal/theme contrast improvements.

---

## [2.1.6] — 2026-12-12 · Mutant Hybrid, DeepPandaWorker.exe & API Hardening

### Added
- **Experimental Mutant Hybrid (`deeppanda-mutant`, `backend/app/mutant_engine.py`)**: combines fast specialist drafting, `deepseek-r1:8b` / deterministic Hallucination & Evidence Gate, automatic Qdrant/workspace/web backtracking, CJK leak guard, and fake-completion/fake-SHA-256 detection.
- **Standalone Worker EXE & Bridge (`DeepPandaWorker.exe`, `tools/DeepPandaWorkerLauncher.cs`, `tools/deeppanda_worker_exe.py`, `backend/app/plugins/worker_bridge.py`)**: atomic read/write/inspect and 16-pair format conversion (`JSON ↔ CSV/TSV/MD/HTML`, `MD/TXT → HTML/JSON`, `Base64 ↔ bytes`, `path → ZIP`) with `.bak` backup, SHA-256 receipts, approval gating, and Qt Tools forms.
- **Readable Qt Approval & Tool Result Previews (`desktop/page_chat.py`)**: `format_approval_preview` and `format_tool_result_html` replace raw escaped JSON dumps with structured Turkish summaries, readable file/diff previews, and execution highlights.
- **Parallel Agent Orchestrator (`backend/app/parallel_orchestrator.py`)** and LinkedIn Software Engineer stack compatibility tests (`backend/tests/test_linkedin_swe_tools.py`).

### Fixed
- **Drive-root `tempfile._mkstemp_inner` freeze**: `desktop/windows_host.py` and `tools/deeppanda_worker_exe.py` reject direct drive-root file paths and use a bounded atomic temp creator instead of `tempfile.NamedTemporaryFile` loops on Windows ACL errors.
- **Program EXE build reliability (`desktop/chat_agent.py`, `backend/app/chat_planning.py`)**: capped Ollama JSON planner token budgets (`3584`/`2048`) with `repeat_penalty=1.12` and `temperature=0.1` to prevent 8192-token greedy hangs; rejected trivial `self.assertTrue(True)` tests, missing stdlib imports, and cross-file undefined test calls via AST pre-checks; auto-enabled `windowed=True` for GUI EXEs (`pygame`, `tkinter`, `PySide6`, etc.); normalized `workspace.run` string commands cleanly; fixed Gemini API key validation and Qt session history sidebar filtering.

### Security
- Added loopback `Host` header DNS-rebinding protection and response security headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`) in `backend/app/main.py`.
- Added `"worker_bridge"` to `ADMIN_ONLY_PLUGINS` (`gateway.py`) and `PUBLIC_WEB_BLOCKED_PLUGINS` (`agentic_core.py`), gated outside-workspace `read`/`inspect` paths behind explicit `approved=True`, blocked Windows system root reads, and disabled `/docs` & `/openapi.json` in `DEEPPANDA_PUBLIC_WEB_MODE` or unauthenticated `API_BEARER_TOKEN`/`DEEPPANDA_REQUIRE_JWT` deployments.

---

## [Unreleased] — 2026-12-11 · Live model arena, DeepPanda persona & grounded answers

### Added
- **Live Model Arena (`backend/app/live_model_arena.py`)**: every question is classified (chat / code / planning / research / math / tool) and installed local models are ranked by *live* answer quality (EWMA) + live latency + measured benchmark priority, with an 8 GB-VRAM spill-over penalty. Vision models are used only for image attachments; embedding models are excluded. Scores persist in `data/model-live-scores.json`.
- **Automatic second opinion**: answers are graded without an extra model call (incoherent text, wrong identity, false refusal, language mismatch, missing code). Answers scoring < 0.6 are regenerated once with the next-ranked model (disabled while token-streaming so the UI never shows two answers); both outcomes feed the scoreboard.
- **`GET /api/models/live-scores`** (per-domain rankings + scoreboard) and **`POST /api/models/live-evaluate`** (`approved=true`; warm-up + 5 deterministic Turkish probes per model: chat, math, code AST, plan, source-grounded fact).
- **DeepPanda persona (`backend/app/persona.py`)**: one consistent warm, direct engineer-teammate identity (TR/EN) for local Ollama, cloud and Sovereign delegate paths; never claims to be a student / Qwen / Alibaba / OpenAI, no cold "I have no feelings", no false "I can't touch files" refusals. Toggle with `DEEPPANDA_PERSONA=off` or `data/persona.json` (`enabled`, `extra_instructions`).
- **Live system facts** measured on every request (plugin/action counts, installed models, cloud sessions, answering model + selection reason) are injected into the system prompt; count/model/version questions are answered from these facts instead of a fragile tool loop.
- Web Studio intent panel shows the live model choice, its reason, answer quality and any retry.

### Fixed
- Sovereign `<CHAT_DIRECT>` / Dream Subcortex / delegate paths now reject garbled token-salad output (`is_incoherent_text`; 0 false positives on 89 stored replies).
- Sovereign code delegation uses the live code ranking, retries a refusing model, and never wraps a refusal in a Python block.
- "Fix your own code" requests run a real read-only `diagnostics.scan` instead of refusing; greetings / capability questions no longer trigger raw tool JSON dumps.
- Removed the irrelevant "Tahmin Edilen Sonraki Adımınız" footer from chat and tool answers.
- **Dependencies (all 9 Dependabot updates verified & applied)**: upgraded `duckdb>=2.0.1,<3` (`2.0.1`), `reportlab>=5.1.3,<6` (`5.1.3`), `langgraph>=1.2.25,<2` (`1.3.2`), `ast-grep-py>=0.51.3,<1` (`0.51.3`), `PySide6>=6.12.1,<7` (`6.12.1`), `diffusers>=0.43.0,<1`, `@modelcontextprotocol/server-sequential-thinking@2.2.0`, `chrome-devtools-mcp@1.15.0`, and `rea-agents@7.0.0` (`274` MCP tools); updated `tools/local-mcp.mjs` and `tools/dp_mcp_cli.py` to resolve `chrome-devtools-mcp` `out/Default/gen/src/bin/` entrypoints. `pip-audit` reports `0` known vulnerabilities.

---

## [2.1.5] — 2026-12-10

### Added
- **80/80 (100%) 6-Exam Sovereign Brain Mastery (`506.01M` Core + `22.72M` Intel iGPU FP16 `DreamSubcortex`)**:
  - **9-Discipline Doctoral Engineering Thinking (`backend/app/phd_engineering_curriculum.py`, `26/26`)**: Mathematical; Chemical; Electronics/RF; Mechanical/Thermo-Fluids; Control/Robotics (DARE LQR + Lyapunov); Civil/Seismic (Newmark-Beta); Materials (Arrhenius-Fick carburization + Griffith-Irwin K_IC); Power Grid (Newton-Raphson AC power flow); and Computer/Systems (Erlang-C queueing + EDF/RMS scheduling + Kripke model checking) solvers verified in isolated `_dp_selftest()`.
  - **11-Domain Enterprise, AI/MLOps, Security, DevOps, Industrial Field (SCADA/TIG Welding/ATM) & SAP/CBAP Curriculum (`backend/app/enterprise_polymath_curriculum.py`, `22/22`)** + SHA-256 sealed dataset datasheet.
  - **Autonomous Doc-to-Markdown -> Embedded Qdrant (`768-D iGPU`, `161` Vectors) -> LoRA + 506M Harvester & 4-Layer Double-Entry ERP Synthesizer (`backend/app/autonomous_erp_and_doc_harvester.py`, `6/6`)**.
  - **Universal Cross-Domain System Synthesizer (`backend/app/cross_domain_synthesizer.py`, `6/6`)**: Fuses Chemical Reactor+SCADA+Double-Entry ERP, RF Electronics+ATM+TIG+Dispatch, and System-One+Lakehouse+MLOps Drift+VANA1 SaaS into self-verifying SQLite WAL systems.
  - **SystemCore v2 Hardware, Bidirectional CRC-8 USB/COM Serial (`SEND_USB`), Windows Event Log Self-Healing `HealthController`, Hardened `shell=False` `EXEC_CMD`, Unsloth 4-Bit NF4 QLoRA -> GGUF -> Ollama & Air-Gapped PyInstaller + Inno Setup `.exe` Forge (`backend/app/systemcore_hardware_agent_curriculum.py`, `8/8`)**.
  - **Human Colloquial Turkish & 70-Plugin Routing Exam (`12/12`)**: natural everyday Turkish requests routed across all 70 locked core plugins. Total: `26 + 22 + 6 + 6 + 8 + 12 = 80/80`.
  - Final model metrics: `DeepPandaBrainCore` `506.01M` params (`val_loss 0.022945`, CUDA); `DreamSubcortex` `sovereign_pro` `22.72M` params, `8` layers, `max_seq_len 3072` (`val_loss 0.000902`), exported as Intel iGPU OpenVINO `GPU.0` FP16 IR.
- **17 new `deeppanda_native_brain` gateway actions** (`phd_engineering_status`, `harvest_phd_engineering`, `run_phd_qualifying_exam`, `enterprise_curriculum_status`, `build_enterprise_curriculum`, `run_enterprise_polymath_exam`, `autonomous_erp_kb_status`, `ingest_docs_to_qdrant_and_training`, `search_qdrant_engineering_kb`, `synthesize_autonomous_erp`, `analyze_job_or_interview`, `synthesis_engine_status`, `build_synthesis_curriculum`, `synthesize_cross_domain_system`, `systemcore_hardware_status`, `build_systemcore_curriculum`, `synthesize_systemcore_v2_bundle`): `deeppanda_native_brain` now exposes `59` actions; the 70 locked core plugins expose `559` actions in total.
- **Embedded Qdrant engineering knowledge base**: `22` documents / `161` vectors, `768-D`, no external Qdrant server required.
- **Distribution**: `DeepPanda-Setup.exe`, sourceless (`.pyc`) `DeepPanda-Trial-Setup.exe`, Microsoft Store `9ND83RZ2W84R` (MSIX `2.1.5.0`), WinGet `2.1.5`, `DeepPanda-Sovereign-500M-BrainPack.zip`. `480B` (`qwen3-coder:480b-cloud`) and `671B` (`deepseek-v3.1:671b-cloud`) in the first-run model wizard run via Ollama Cloud Bridge (~`0 MB` local disk).
- **Zero-Server Yandex Disk & Live Interactive AI Benchmark Comparison Web Portal (`dist/yandex_disk_serverless_portal/`)**:
  - Bilingual (`TR / EN`) 6-axis SVG Radar chart, grouped metric bars, Cloud-vs-Local ROI calculator, 11-card Capabilities Atlas, and incognito/CORS-safe Yandex Disk Cloud API (`cloud-api.yandex.net`) live connector.

### v2.1.5 audit hardening

#### Routing, chat & API
- Deterministic zero-LLM heuristic intent routing fallback when `intent_router` is unavailable (or a `freellmapi:` model is selected); the `PluginNotFoundError` warning is no longer emitted.
- Natural-language Sovereign synthesis proposals for Autonomous ERP, cross-domain systems, SystemCore v2 bundles and Qdrant document ingest; they are returned as approval-gated `pending_tool_proposal` previews and model output can never self-approve (`approved` is stripped from model-generated arguments).
- Replaced 8 phantom auto-tool actions in the Sovereign safe auto-tool list with real manifest actions and added the read-only v2.1.5 actions (`search_qdrant_engineering_kb`, `autonomous_erp_kb_status`, `analyze_job_or_interview`, `synthesis_engine_status`, `systemcore_hardware_status`, `system_one_decide`, `neural_expert_atlas`, `intel_igpu_status`, `phd_engineering_status`, `enterprise_curriculum_status`, `windows_host.status`, `updater.status`, `reports.status`).
- Embedded Qdrant KB search added to the chat read-only tools, `/api/agent/stream` `search_docs`, and `/v1/chat/completions`.

#### Security & reliability
- 13 heavy write/training actions added to admin-only RBAC (`ADMIN_ONLY_ACTIONS`).
- UTF-8 subprocess decoding (`encoding="utf-8", errors="replace"`) in 9 plugins (`diagnostics`, `assets`, `evaluation`, `ktransformers_bridge`, `poc_lab`, `redteam_eval`, `scada_studio`, `system`, `workspace`).
- `diagnostics` no longer reports a false Ruff pass when Ruff is missing or returns no output.
- `tools/deeppanda_doctor.py` detects the embedded Qdrant KB and the Sovereign native brain and checks the 70-plugin / v2.1.5 capabilities.
- VANA1 licensing adds `biennial`/`2year` (730 days) and `triennial`/`3year` (1095 days) plans next to `monthly`, `quarterly`, `annual` and `lifetime`; existing keys stay valid (same Ed25519 root).

#### Packaging & launchers
- Sourceless (`.pyc`) fixes for the 14 `cli/*.cmd` wrappers (`python -m tools.dp_mcp_cli`), the installer graph build and the encrypted backup task.
- `run-web.ps1` uses `--profile web`; faster `run-desktop.ps1` cold start; MSIX build no longer uses `Invoke-Expression`.

#### Desktop Qt & Web Studio
- Fixed desktop form shadowing: `desktop/forms.py:load_groups()` merges per `(plugin, action)`, so previously hidden web forms are reachable again.
- +41 tool forms (including `agent_harness`): Web Studio now has 405 forms in 55 groups (`frontend/tools.js` → `desktop/tool_forms.json`); Qt Desktop Tools shows 443 forms (web + desktop-only + 33 Windows host forms); Qt catalog has 32 cards.
- Engineering Hub (`/engineering-hub.html`) grew from 10 to 14 studios: 9-Discipline PhD & 11-Domain Enterprise Exams; Autonomous ERP & Qdrant 768-D Memory; Cross-Domain System Synthesizer; SystemCore v2 Serial Port & Offline EXE.
- TR/EN i18n fixes (page title, tree items, placeholders, lazily created forms) and a Web Studio send-button overflow fix.

#### Verification
- `pytest backend/tests desktop/tests`: 934 passed, 2 skipped (1,631 subtests).

> Note: there is no separate `[2.1.4]` release; versioning went directly from `2.1.3` to `2.1.5`.

---

## [2.1.3] — 2026-12-09

### Fixed
- **Self-Healing Reinstall & Clean Uninstall Hardening (`packaging/windows/Install-DeepPanda.ps1`, `packaging/windows/Uninstall-DeepPanda.ps1`, `run-desktop.ps1`)**:
  - Removed the false-positive existing-directory block when `%LOCALAPPDATA%\Programs\DeepPanda` contains leftover subdirectories (such as `_tmp` or preserved `data/`) after an uninstall or interrupted update, while retaining strict `ReparsePoint` (symlink/junction) protection.
  - Hardened process termination on upgrade/uninstall to stop child Python/uvicorn processes referencing the install root, added 3-attempt Defender-safe `ExtractToFile` retries, smart upgrade disk-space thresholds, multi-attempt directory cleanup on uninstall, and `&&` Qt mnemonic escaping in `ModelInstallerDialog`.

---

## [2.1.2] — 2026-12-09

### Added & Fixed
- **Interactive First-Run & On-Demand AI Model Selection & Auto-Installer Wizard (`desktop/model_installer_dialog.py`, `packaging/ollama/Ensure-LocalModels.ps1`)**:
  - Automatically detects system RAM, free disk, GPU, and Ollama service state on first launch (and anytime from the **`📥 Modeller / Models`** Chat toolbar button), presenting a multi-select catalog from **DeepPanda Sovereign Cortex `506M` + `22.72M` BrainPack** (`SHA-256` verified) and **`Qwen 2.5 Coder 1.5B` / `3B` / `7B` / `14B` / `32B`**, **`DeepSeek-R1 8B`**, **`Llama 3.3 70B`** up to **`Qwen3-Coder 480B` & `DeepSeek-V3.1 671B` (`500B+` class)** with automatic zero-UAC user-mode Ollama installation (`OllamaSetup.exe /VERYSILENT`) and 3 specialist Modelfile profiles.
- **Zero-Config Clean-PC Chat Fallback, First-Launch Model Dropdown & Microsoft Store Bootstrap Hardening**:
  - Fixed `MainWindow` initial tab activation so `ChatPage.activate()` populates the model selector immediately on first launch; moved `🌐 TR | EN` badge onto the subtitle row to prevent overlap on narrow sidebars.
  - Added single-instance OS Named Mutexes (`Local\DeepPandaStoreBootstrapMutex`, `Local\DeepPandaInstallMutex`) + dark WinForms live progress splash in `DeepPandaStoreBootstrap.cs` to prevent concurrent `[WinError 32]` pip collisions on double-click.
  - Added automatic `Sovereign Cortex` fallback when `Otomatik` chat is used before external models are installed.

---

## [2.1.1] — 2026-12-08

### Added
- **Live Bidirectional English & Turkish (`🌐 EN / TR`) Localization Across Desktop Qt & Web Studio (`desktop/i18n.py`, `frontend/i18n.js`)**:
  - One-click `🌐 TR | EN` language switcher in the PySide6 Qt Control Center (`desktop/app.py`, `desktop/wizard_onboarding.py`, persisted in `Settings.ui_language`) and across all 4 Web Studio pages (`/`, `/engineering-hub.html` 10 Studios, `/portal.html`, `/pe-lab.html`, persisted in `localStorage.dp_ui_lang` with automatic browser-locale detection).
  - Full bilingual (`🇬🇧 English | 🇹🇷 Türkçe`) official public documentation & Gumroad `VANA1` Ed25519 license storefront integration (`30-Day`, `1-Year`, `2-Year`, `3-Year` plans).

---

## [2.1.0] — 2026-12-08

### Added
- **Clean-Room `System-One` Zero-Generation Probabilistic Decision Gate & 64-Cell Learned Expert Atlas (`backend/app/sovereign_system_one.py`, `backend/app/intel_igpu_coprocessor.py`, `POST /v1/systemone`)**:
  - Evaluates closed-world engineering decisions (`choice`, `noul`/`boolean`, `score`) over PR diffs, SCADA telemetry, security findings, and release gates in a single batched forward pass on `openvino:GPU.0` with **`0` generated tokens**, Contextual PMI Calibration, exact Boltzmann posterior probabilities ($\sum p_i = 1.0$), normalized Shannon entropy, and calibrated confidence (`abstain_recommended`).
  - **Persistent 64-Cell Neural Expert Heat Atlas & 1-Layer-Ahead Markov Router-Lookahead Prefetch (`dp_pathway_atlas.json`)**: Learns active expert firing patterns across `8 Layers × 8 Experts` (`64` cells), dynamically assigning blocks across the 3-tier memory hierarchy (`16 HOT_VRAM_PINNED` → `32 WARM_IGPU_SHARED_47GB` → `16 COLD_NVME_STREAM`) and predicting next-layer experts online.
  - **10th Engineering Hub Studio (`⚡ System-One Karar & 64-Uzman Haritası`)**: Live XSS-safe 900×340 SVG neural firing matrix + posterior probability bars on `/engineering-hub.html`, `deeppanda_native_brain.system_one_decide`, `deeppanda_native_brain.neural_expert_atlas`, and `POST /v1/systemone`.

---

## [2.0.2] — 2026-12-08

### Added
- **Heterogeneous Dual-GPU & Intel Integrated GPU (`47.7 GB` Shared Pool) Co-Processor Engine (`backend/app/intel_igpu_coprocessor.py`)**:
  - Automatic Windows WDDM 3.x Shared GPU Memory (`75%` / `50%`), OpenVINO `GPU.0` Unified Shared Memory, Vulkan 1.4 multi-adapter, and Intel QuickSync (`av1_qsv`, `hevc_qsv`, `h264_qsv`, `vp9_qsv`) topology discovery + 30B–70B `CUDA0,Vulkan0` layer-split planner (`system.heterogeneous_gpu_plan`, `edge_export` `rtx4060_plus_intel_igpu_47gb`).
  - **Two-Stage Native OpenVINO FP16 Compressed IR (`44.2 MB`) + Pre-Compiled `.blob` Fast-Load (`153.6 ms`) + Static KV-Cache Decode Engine**: Runs the `22.72M` `DreamSubcortex` (`sovereign_pro` 8L) directly in-process on the Intel iGPU (`openvino:GPU.0`) with **`0.0 MB` discrete RTX VRAM consumption**, **`185.2 ms`** query latency, and **`12/12` (`100%`)** exact output parity.
  - **Zero-dGPU-VRAM 768-D Semantic Vector Embeddings (`intel-igpu-embed:768`)**: Offloads RAG/Knowledge vectorization (`~10.8 ms`/chunk) onto `openvino:GPU.0` (`deeppanda_native_brain.intel_igpu_embed`, `ollama.embed`, `knowledge`) so Ollama never evicts the primary coding LLM from discrete GPU VRAM.
  - **Intel QuickSync Hardware Video Encoding & 9-Studio Engineering Hub + Intel XTU Silicon Advisor**: Automatic `h264_qsv` hardware video trim acceleration with transparent `libx264` fallback in `media.py`, `system.xtu_tuning_advisor` + live Dual-GPU/XTU SVG architecture map on `/engineering-hub.html`, and official `tools/Apply-DeepPanda-XTU-Tuning.ps1` helper.

---

## [2.0.1] — 2026-12-07

### Added & Fixed
- **2-Strike Failure Escalation & Upgraded `22.72M` `sovereign_pro` DreamSubcortex GPU Evolution (`backend/app/dream_subcortex.py`, `backend/app/main.py`, `deeppanda_native_brain.human_gap_exam_and_evolve`)**:
  - Added 2-attempt runtime & exam retry loop (`temperature=0.0` → `temperature=0.38`); when 2 consecutive attempts fail, DeepPanda automatically logs the deficiency into `discovered_gaps.jsonl`, upgrades `DreamSubcortex` from `13.77M` (`balanced` 6L) to **`22.72M` (`sovereign_pro` 8L/8H/448d/640ctx)**, trains on RTX 4060 GPU (`val_loss = 0.000477`), and passes the expanded **12-probe Human Colloquial Turkish + 70-Plugin + Live `_dp_selftest()` Exam (`12/12`, `100%`)** while keeping the `506.01M` Master Core 100% protected.
- **Human-Exploratory Adversarial Tests & Real-World Edge-Case Hardening**:
  - Rewrote `v1.8`–`v2.0` test suites with messy real-world human workflows and fixed 5 discovered edge cases: Python 3.12 root-package `ModuleNotFoundError` + proactive AST missing-import healing in `autonomous_engineer.py`, Windows UTF-8 BOM + `--hash` continuations in `sbom_compliance.py`, blank optional numeric form fields (`""`) & graceful `422` validation in `digital_twin_sim.py` / `finops_observatory.py` / `chaos_resilience.py`, hyphenated lowercase IBANs + parenthesized Turkish phones (`+90 (532)...`) in `privacy_dlp.py`, board family aliases in `scada_studio.py`, and task-bleed filtering in `verify_native_chat_relevance`.

---

## [2.0.0] — 2026-12-07

### Added
- **70 Locked Core Plugins Milestone & Sovereign Cortex v2.0 Natural-Language Routing (`backend/app/sovereign_cortex.py`, `backend/app/dream_subcortex.py`)**:
  - Expanded locked core ecosystem to **70 plugins (`533` actions)**, `54` tool groups (`403` Qt forms), `28` Qt Catalog entries, and updated Sovereign Cortex 506M + DreamSubcortex self-awareness and Turkish natural-language auto-tool routing (`detect_sovereign_readonly_tool`).
- **SRE Chaos Engineering, 3-State Circuit-Breaker & Google SRE Multi-Window SLO Lab (`backend/app/plugins/chaos_resilience.py`)**:
  - Added locked core plugin #66 (`status`, `simulate_circuit_breaker`, `benchmark_retry_strategies`, `calculate_slo_burn_rate`, `export_resilience_report`) with inline SVG circuit-breaker state timelines, Full-Jitter retry storm reduction benchmarks, and 1h/6h/72h SLO burn-rate alerting.
- **Symbolic Finite-State-Machine Model Checker & Python Contract Prover (`backend/app/plugins/formal_verifier.py`)**:
  - Added locked core plugin #67 (`status`, `verify_state_machine`, `detect_deadlocks_and_livelocks`, `audit_python_contracts`, `export_proof_certificate`) implementing Kripke BFS safety reachability + minimal counterexample traces, Tarjan SCC deadlock/livelock cycle detection, and Python Design-by-Contract AST auditing.
- **Offline Infrastructure-as-Code CIS / SLSA Security Shield (`backend/app/plugins/iac_shield.py`)**:
  - Added locked core plugin #68 (`status`, `audit_dockerfile`, `audit_compose_or_k8s`, `audit_github_workflow`, `generate_hardened_iac`) auditing Dockerfiles, Compose, Kubernetes Pod Security (`Restricted`), and GitHub Actions SLSA script injection, and synthesizing 100/100 CIS-hardened manifests.
- **Edge AI & GGUF Quantization VRAM + KV-Cache Planner (`backend/app/plugins/edge_export.py`)**:
  - Added locked core plugin #69 (`status`, `plan_quantization_vram`, `hardware_fit_matrix`, `generate_ollama_modelfile`, `save_deployment_recipe`) calculating GQA KV-Cache + GGUF (`Q4_K_M`..`BF16`) VRAM fit and memory-bandwidth tok/s across RTX 8GB, RTX 4090, Jetson Orin Nano, Apple Silicon, and CPU AVX2.
- **Checksum-Verified KVKK / GDPR Data-Loss-Prevention (DLP) & k-Anonymity Studio (`backend/app/plugins/privacy_dlp.py`)**:
  - Added locked core plugin #70 (`status`, `scan_pii_and_secrets`, `redact_for_cloud_prompt`, `evaluate_k_anonymity`, `export_dlp_audit_log`) with mathematical checksum verification for Turkish Republic ID (`TCKN` Mod-10), Turkish IBAN (`ISO-7064` Mod-97), and Credit Cards (`Luhn`), plus HMAC pseudonymization and tabular $k$-anonymity / $l$-diversity scoring.

---

## [1.9.0] — 2026-12-07

### Added
- **CycloneDX 1.5 SBOM, Supply-Chain Security & EU CRA / KVKK Compliance Studio (`backend/app/plugins/sbom_compliance.py`)**:
  - Added locked core plugin #62 (`status`, `generate_sbom`, `audit_licenses`, `scan_supply_chain_risks`, `cra_kvkk_assessment`, `export_compliance_bundle`) generating deterministic CycloneDX 1.5 BOM JSON with `purl` references, SPDX copyleft contamination checks, Levenshtein-1 typosquatting + lifecycle-hook + Shannon-entropy secret scanning, and SHA-256 sealed EU Cyber Resilience Act (CRA) + KVKK compliance certificates.
- **OpenAPI 3.1 Contract Designer, OWASP API Top 10 Linter & Multi-Language SDK Forge (`backend/app/plugins/api_forge.py`)**:
  - Added locked core plugin #63 (`status`, `design_openapi_spec`, `lint_api_security`, `generate_typed_sdk`, `generate_contract_tests`, `save_api_bundle`) synthesizing RFC 9457 `ProblemDetails`-hardened OpenAPI 3.1.0 contracts, auditing against OWASP API Security Top 10 (2023), and generating syntax-verified Python (`httpx`), TypeScript (`fetch`), and C# (`HttpClient`) client SDKs plus runnable `unittest` contract suites.
- **Industrial FOPDT PID Digital Twin, ISO 10816-3 Vibration/Bearing Analyzer & RUL Engine (`backend/app/plugins/digital_twin_sim.py`)**:
  - Added locked core plugin #64 (`status`, `tune_pid_controller`, `simulate_plant_twin`, `analyze_vibration_bearing`, `estimate_rul`, `export_twin_report`) providing Skogestad IMC (SIMC) / Ziegler-Nichols / Cohen-Coon PID auto-tuning with inline SVG step-response charts, Goertzel/DFT 1X/2X/BPFO bearing fault diagnostics under ISO 10816-3 (`Zone A..D`), and 90%-confidence Remaining Useful Life (RUL) forecasting.
- **AI FinOps, Local GPU vs Cloud Energy/Carbon ROI & Structural Prompt Compressor (`backend/app/plugins/finops_observatory.py`)**:
  - Added locked core plugin #65 (`status`, `estimate_roi_and_energy`, `compress_prompt_context`, `recommend_routing_budget`, `record_usage_event`, `cost_breakdown_report`) comparing local GPU electricity (`kWh` / `kgCO2`) against Cloud APIs with inline SVG cost charts and lossless code-block-preserving RAG prompt deduplication.
- **Web Studio Engineering Hub (`/engineering-hub.html`, `/engineering-hub.js`) & Qt Catalog Expansion**:
  - Added interactive dark-theme Engineering Hub dashboard, XSS-safe `data:image/svg+xml;base64` chart previews in `frontend/tools.js`, 24 new forms (`378` Qt forms across `49` groups), and 4 new Qt Catalog entries (`23` total).

---

## [1.8.0] — 2026-12-07

### Added
- **Sovereign Cortex v1.8 Self-Healing Autonomous Software Engineer (`backend/app/autonomous_engineer.py`, `deeppanda_native_brain.{engineer_status,engineer_project,self_heal_project}`)**:
  - Added multi-step software engineering state machine (`architect` → `ast_guard` → `unittest_run` → `self_heal_round_*` → `seal_receipt`) that builds multi-file `DP-PureCode` projects, runs isolated `unittest` discovery, diagnoses Python tracebacks (`SyntaxError`, `ZeroDivisionError`, `NameError`, `ModuleNotFoundError`), applies deterministic AST/source repairs, and records successful self-healing lessons into `live_telemetry.jsonl`.
- **Multimodal Vision-to-UI Studio & Local Voice Command Bridge (`backend/app/vision_ui_studio.py`, `media.vision_to_ui`, `speech.{synthesize_system_tts,voice_command_preview}`)**:
  - Added offline Pillow spatial/palette layout extraction generating syntax-verified runnable UI applications across `pyside6_qt` (`--self-test`), `responsive_html`, and `tkinter_gui`, plus offline Windows SAPI / PCM `.wav` TTS synthesis and human-reviewed Turkish voice command routing.
- **Live SCADA NAMUR NE43 Telemetry Simulator & Commissioning Report (`scada_studio.{simulate_live_telemetry,generate_engineering_report}`)**:
  - Added multi-tick 4–20 mA industrial telemetry simulation (`normal_pid`, `wire_break_fault`, `overrange_spike`, `hihi_thermal_trip`, `e_stop_emergency`) with live gauges, signed Modbus RTU CRC-16 frames, inline dark-theme SVG trend chart, and SHA-256 sealed commissioning engineering reports.
- **Ed25519 Signed Auto-Updater Staging & Qt Onboarding Wizard (`updater.{onboarding_status,download_and_stage_update}`, `desktop/wizard_onboarding.py`)**:
  - Added SSRF-checked HTTPS update downloader verifying Ed25519 manifest signatures, exact SHA-256 digests, and byte lengths before atomic staging, plus the interactive Qt First-Run Onboarding & Update Wizard (`Sistem → İlk kurulum sihirbazı`) and Command Center v1.8 quick actions.

---

## [1.7.4] — 2026-12-06

### Fixed & Added
- **256-Group Pagination & First-Shot AST Guards for Natural `.exe` Packaging (`desktop/chat_agent.py`, `backend/app/main.py`, `backend/app/sovereign_cortex.py`)**:
  - Replaced the legacy 64-group hard ceiling in `ChatAgent` with automatic `tool_pages` pagination up to **256 tool groups** (`61` API plugins + MCP servers + `desktop:system`).
  - Added pre-approval AST guards on `project_create` (normalizing redundant `projects/<slug>/` path prefixes, wrapping top-level `while` loops under `if __name__ == '__main__':`, blocking non-deterministic `assertEqual` random calls, and auto-attaching finite `--self-test` CLI exit guards) so multi-turn `"sen yap"` builds pass `project_test` and `project_package` in a single pass.
  - Prevented autonomous `<TASK=TOOL_CALL>` executions (`system`, `database`, `diagnostics`, `graphify`, `scada_studio`, `windows_watchdog`, etc.) from falling through into `PURECODE` synthesis.

---

## [1.7.3] — 2026-12-06

### Fixed & Added
- **Mandatory Tool-Mode Gate (`<TOOL_CALL_DIRECT>` / `<TOOL_EXEC_VERIFIED>`) vs `<CHAT_DIRECT>` (`backend/app/sovereign_cortex.py`, `backend/app/main.py`, `desktop/chat_agent.py`)**:
  - Added open-ended approval carry-over (`"sen yap"`, `"tamam yap"`, `"sen kaydet"`, `"uygula"`) across both prior user requests and prior assistant offers so open-ended confirmations trigger real file/project/EXE tools instead of text-only chat replies.
  - Wired 506M `<TASK=TOOL_CALL>` autonomous execution across safe actions of all registered plugins in `/api/chat` (`mode="agent"`), prevented `<CHAT_DIRECT>` from masking tool runs, and added `<TOOL_EXEC_VERIFIED>` receipts whenever `ChatAgent` executes host/MCP/API tools.
  - Added deterministic default target directory resolution (`Desktop\DeepPanda_Projeler`, default Desktop `.exe` delivery on unspecified path, and `agent_sandbox/<slug>.py` `workspace.preview_write` target resolution) so unspecified save paths never stall tool execution.

---

## [1.7.2] — 2026-12-06

### Fixed & Added
- **Multi-Turn EXE & Custom Target Path Delivery (`desktop/chat_agent.py`, `desktop/program_projects.py`, `desktop/windows_host.py`, `backend/app/plugins/windows_host.py`, `backend/app/program_verification.py`)**:
  - Added optional `deliver_path` support to `windows_host.project_package` so smoke-verified `--onefile` Windows `.exe` builds can be delivered directly to any user-specified local folder or `.exe` path (alongside Windows Desktop delivery), with full path validation and SHA-256 copy verification.
  - Added multi-turn session continuity (`_resolve_session_continuity`) so unfulfilled `.exe`, Desktop, or custom-folder save requests and agreed game/app rules carry across conversational turns (e.g. rule clarification followed by `"bu kurallara göre oyunu yaz"`).
  - Expanded Turkish natural `.exe` & save verb recognition (`"exe'ye çevirip"`, `"masa üstüne kayıt et"`, `"olarak kaydet"`, explicit drive paths), auto-detected third-party PyPI wheels (`pygame==2.6.1`, etc.) from generated `.py` AST imports for `project_environment`, and added `--self-test` smoke-argument auto-wiring.
- **Sovereign Cortex Executive Tool-Plan Bridge (`backend/app/main.py`)**:
  - Fixed `/api/chat/tool-plan` for `deeppanda-sovereign` / `native-brain` to match `api:<plugin>` tool groups and automatically delegate complex multi-file JSON schemas (`project_create`, `file_write`, `project_package`, etc.) to the local structured planner.

---

## [1.7.1] — 2026-12-06

### Added & Fixed
- **Isolated Dream Subcortex (`13.77M` Hippocampus) & 506M Master Core Interrogation (`backend/app/dream_subcortex.py`, `backend/app/idle_dream_evolver.py`, `backend/app/native_brain_core.py`)**:
  - Routed autonomous idle sleep consolidation (`IdleDreamEvolver`) exclusively into a quarantined `13.77M` `DreamSubcortexManager` (`data/native_brain/dream_subcortex/dream_subcortex.pt`) instead of mutating the `506.01M` Master Core directly.
  - Added 5-probe multi-task interrogation (`CHAT`, `PURECODE`, `TOOL_CALL`, `PLAN`, `EXECUTIVE`) so the `506.01M` Master Core validates Subcortex outputs before consulting it at runtime, automatically generating corrective mentorship datasets (`mentor_subcortex`) whenever Subcortex scores drop below `0.80`.
  - Added dual `Anti-Downgrade` (parameter count guard) and `Anti-Regression` (probe sanity guard) locks inside `save_brain_bundle()`, zero-stutter output deduplication, `/api/health/startup` `7/7` local GPU Judge fallback readiness, and Turkish capability-question routing (`-abilir/-ebilir misin` → `CHAT_DIRECT`).

---

## [1.7.0] — 2026-12-06

### Added
- **506.01M `sovereign_500m` GQA+RoPE+SwiGLU Native Brain & 61-Plugin Omniscient Grounding (`backend/app/native_brain_core.py`, `backend/app/deeppanda_omniscient_dataset.py`, `backend/app/plugins/scada_studio.py`)**:
  - Scaled `DeepPandaBrainCore` (`sovereign_500m`) to **506,010,880 parameters** (`28` layers, `d_model=1280`, `20Q:4KV` 5:1 Grouped-Query Attention, `RoPE`, `SwiGLU`, `KahanBF16AdamW`, `985.2 MB` `BF16` footprint fitting comfortably within 8 GB Laptop VRAM).
  - Built `deeppanda_omniscient_dataset.py` covering all **61 locked plugins (`474` actions)** across `1,898` omniscient samples (`6,700+` unified training samples), achieving `8/8` (`100%`) indirect `<TOOL_EXEC>` grounding across industrial `scada_studio` (IEC 61131-3 PLC / Modbus RTU CRC-16 / 4–20 mA) and `windows_watchdog` scenarios.
  - Submitted `DeepPanda-Store-PartnerCenter.msix` to Microsoft Partner Center (`Store ID: 9ND83RZ2W84R`).

---

## [1.6.0] — 2026-12-05

### Added
- **Sovereign Titan (`144M` GQA, `2048` Context), Self-Healing `_dp_selftest()` Sandbox & Tool-Calling Engine (`backend/app/native_brain_core.py`, `backend/app/sovereign_cortex.py`)**:
  - Added Grouped-Query Attention (`GQA`), `2048`-token rotary context window, isolated `_dp_selftest()` execution sandbox, RAG semantic memory recall, `<TASK=TOOL_CALL>` head, SSE token streaming, `/v1/chat/completions` OpenAI compatibility, and Hugging Face / MIT dataset harvesters (scaling through `v1.5.0` `51.3M` and `v1.4.5` `22.7M`).

---

## [1.4.3] — 2026-12-05

### Added
- **Curiosity-Driven Disk Explorer (`DiskCuriosityExplorer`, `backend/app/disk_curiosity_explorer.py`)**:
  - Autonomously walks configured drives/roots (defaulting to `F:\`) in curiosity-ranked batches while strictly skipping system folders (`$RECYCLE.BIN`, `System Volume Information`), license/key vaults (`*License-Admin*`, `license_admin`), Docker volumes (`*Docker-Data*`), and any file containing secret/token patterns.
  - Distills standalone Python functions/dataclasses into `DP-PureCode` (`<TASK=PURECODE>`), Markdown engineering docs & Ollama `Modelfile` profiles into `<TASK=PLAN>`, and `.exe` headers into architecture lessons, queuing them into `live_telemetry.jsonl` for automatic idle GPU consolidation via `IdleDreamEvolver`.

---

## [1.4.2] — 2026-12-05

### Added
- **Idle-Aware Autonomous Sleep Consolidation (`IdleDreamEvolver`, `backend/app/idle_dream_evolver.py`)**:
  - Added automatic background Experience-Replay GPU consolidation triggered strictly when unabsorbed `live_telemetry.jsonl` lessons exist (`pending >= min_new_lessons`), keyboard/mouse has been idle (`Win32 GetLastInputInfo >= min_user_idle_seconds`), NVIDIA GPU utilization is low (`<= 25%`, `>= 2 GB` free VRAM), and cooldown has elapsed.
  - Spawns the `.venv-native-brain` GPU trainer under `BELOW_NORMAL_PRIORITY_CLASS` (`0x00004000`) on Windows so foreground responsiveness is never impacted, logs dream cycles to `dream_consolidation_log.jsonl`, and exposes `idle_evolve_status` & `configure_idle_evolution` across FastAPI, Qt Control Center, and Web Studio.

---

## [1.4.1] — 2026-12-05

### Added
- **Zero-Touch Autonomous Local AI Radar, Curiosity PE Binary Inspector & Workspace Diff Harvester (`backend/app/ai_radar_and_curiosity.py`, `backend/app/openai_compat.py`)**:
  - **`LocalAIRadar`:** Automatically discovers running and installed AI runtimes, model servers, and coding agents (`Ollama`, `LM Studio`, `llama.cpp`, `Jan`, `GPT4All`, `Cursor`, `Windsurf`, `VS Code + Continue/Cline`, `Claude`, `Gemini CLI`, `Antigravity`) and queries documented localhost endpoints (`/api/ps`, `/api/tags`, `/v1/models`) to track VRAM-loaded models without manual user input.
  - **`CuriositySoftwareInspector`:** Pure-Python bounds-checked static PE (`MZ`/`PE\0\0`) analyzer that inspects intriguing non-OS executables on demand or autonomously (`curiosity_score`), detecting compiler/runtime stacks (`CUDA`, `GGML`, `ONNX`, `Go`, `Rust`, `Electron`, `Qt6`, `.NET`, `PyInstaller`) and recording architectural `<TASK=PLAN>` lessons into `live_telemetry.jsonl`.
  - **Hands-Free Startup Daemon & `/v1` Bridge Hook:** Auto-starts background AI Radar + Workflow Sensor on local desktop startup (`lifespan` in `main.py`) and hooks `/v1/chat/completions` (`openai_compat.py`) + watched workspace `.py` diffs into `DP-PureCode` distillation.

---

## [1.4.0] — 2026-12-05

### Added
- **DeepPanda Sovereign Cortex — Executive Micro-Brain, `DP-PureCode` Dialect, Multi-AI Shadow Harvester & Workflow Predictor (`backend/app/sovereign_cortex.py`, `backend/app/native_brain_core.py`, `backend/app/plugins/deeppanda_native_brain.py`)**:
  - **`DP-PureCode` Signature Coding Dialect:** Added AST canonicalizer & signature scorer (`canonicalize_to_dp_purecode`, `analyze_dp_code_signature`) rewriting bare `except:` blocks, enforcing `# [DP:CONTRACT]` / `# [DP:CORE]` / `# [DP:SELFTEST]` three-zone immutable `@dataclass(slots=True, frozen=True)` architecture, and injecting built-in `--selftest` self-verification into generated and harvested modules.
  - **Multi-AI Shadow Harvester (`MultiAIShadowHarvester`):** Wired passive background distillation into `/api/chat` (`backend/app/main.py`) so verified code and structured plans produced by external/local models (Ollama, Claude, GPT, Gemini) are rewritten into `DP-PureCode`, scored for prediction surprise, and fed into `live_telemetry.jsonl`.
  - **Privacy-Safe Local Workflow Sensor & Next-Intent Predictor (`WorkflowActivitySensor`, `<TASK=PREDICT>`):** Tracks foreground developer stack transitions (`ide_vscode`, `shell_powershell`, `deeppanda_studio`, etc., strictly redacting private/sensitive titles) to predict the user's next step and prepare proactive assistance.
  - **Executive Command & Experience-Replay Evolution (`<TASK=EXECUTIVE>`, `deeppanda-sovereign` chat mode, `evolve_now`):** Put `DeepPandaBrainCore` in executive command with 7 native task heads (`PURECODE`, `PREDICT`, `EXECUTIVE`, `PLAN`, `CODE`, `QA`, `DECIDE`), self-reflection ledger, and incremental RTX GPU evolution.

---

## [1.3.3] — 2026-12-05

### Added
- **From-Scratch Native Brain (`DeepPandaBrainCore`) & 8-Micro-Agent EXE Pipeline (`backend/app/native_brain_core.py`, `backend/app/plugins/deeppanda_native_brain.py`, `setup-native-brain.ps1`)**:
  - Built a complete from-scratch ByteLevel BPE Tokenizer (`vocab_size=4096`) and Decoder-Only Transformer (`RMSNorm` + `SwiGLU` + `RoPE` + PyTorch 2.x SDPA FlashAttention + BF16 mixed precision + `weights_only=True` safe checkpointing) trained across 4 structured task tags: `<TASK=PLAN>`, `<TASK=CODE>`, `<TASK=QA>`, and `<TASK=DECIDE>`.
  - Added 100% Clean-Room proprietary mathematical scorers (`kl_divergence`, `keyword_rate`, `response_length_ratio`, `hidden_shift_score`) with zero AGPL third-party dependency, 90/10 train/validation dataset splitting, and a `live_telemetry.jsonl` self-feeding flywheel.
  - Added 8-agent autonomous production & self-healing pipeline (`agent_01_planner` → `agent_02_code_fixer` → `agent_03_py_writer` → `agent_04_test_runner` → `agent_05_qa_critic` → `agent_06_exe_builder` → `agent_07_mounter` → `agent_08_smoke_tester`) supporting both `zero_qwen` (100% native scratch weights) and `hybrid_flywheel` (local Ollama teacher distillation), isolated GPU execution via `.venv-native-brain` (preserving the 17 MB core installer), Qt Control Center & Web Studio UI forms, and unit/GPU test suite [`backend/tests/test_deeppanda_native_brain.py`](backend/tests/test_deeppanda_native_brain.py).

---

## [1.3.2] — 2026-12-04

### Added
- **Microsoft Store (MSIX) + WinGet Packaging Pipeline (`packaging/microsoft-store/*`)**:
  - Added `Build-MicrosoftStorePackage.ps1` producing a schema-validated, Authenticode-signed `dist\DeepPanda-Store.msix` (`+ .sha256`) via Windows 10/11 SDK `MakeAppx.exe`, plus Microsoft `winget-pkgs` 1.6.0 manifests (`packaging/microsoft-store/winget/*.yaml`).
  - Added read-only `WindowsApps`-compliant bootstrapper `DeepPandaStoreBootstrap.cs` (`DeepPanda-StoreLauncher.exe`), `AppxManifest.template.xml` (`Windows.FullTrustApplication` / `rescap:runFullTrust`), deterministic Pillow tile generator `generate_store_assets.py` (`44x44`, `50x50`, `150x150`, `310x150`, `310x310`), and automated payload secret-leak verification.
  - Included `packaging\ollama` Modelfiles inside `Build-DeepPandaSetup.ps1` customer payload while strictly excluding `tools/license_admin` and vendor signing tools.
- **VANA1 Licensing Completion & MSIX Channel Detection (`backend/app/plugins/licensing.py`, `tools/deeppanda_keygen_gui.py`, `docs/MICROSOFT_STORE_VE_LISANS_REHBERI.md`)**:
  - Added `detect_msix_package_identity()` (Win32 `GetCurrentPackageFullName` + `DEEPPANDA_MSIX_PACKAGE_FULL_NAME` / `DEEPPANDA_DISTRIBUTION_CHANNEL`) exposing `distribution_channel` (`"microsoft_store_msix"` | `"direct_win32"`) and `msix_package_full_name` in `licensing.status`.
  - Added 6th tab **`⇄ Cihaz Transferi`** to `DeepPanda-License-Studio.exe` (`tools/deeppanda_keygen_gui.py`) wired to `transfer_license()` with remaining-day preservation and ledger recording.
  - Added operations & Microsoft Partner Center submission guide [`docs/MICROSOFT_STORE_VE_LISANS_REHBERI.md`](docs/MICROSOFT_STORE_VE_LISANS_REHBERI.md) and unit test suite [`backend/tests/test_ms_store_and_licensing_ready.py`](backend/tests/test_ms_store_and_licensing_ready.py).

---

## [1.3.1] — 2026-12-03

### Added
- **Standardized Tool Response Envelope & Anti-Loop Exit Gate (`backend/app/tool_envelope.py`, `chat_tools.py`, `agent_sse.py`, `Modelfile.tool-agent`)**:
  - Added `wrap_tool_result()` and `build_tool_envelope()` wrapping every `role: "tool"` output in `{ok, has_data, status, tool, call_count, error, data, next_action}` with semantic empty-container detection (`results=[]`, `matches=[]`, `count=0`, `found=false`) and Python stack-trace sanitization (`<= 300` chars).
  - Added `ToolCallBudgetTracker` (`call_counts`, `consecutive_non_ok`, automatic `exhausted_tools` schema pruning) across `/api/chat`, `/api/chat/stream`, and `/api/agent/stream` (`envelope` metadata included in `event: tool_result`), plus explicit Exit Gate rules in `main.py` and `Modelfile.tool-agent`.
  - Added unit test suite [`backend/tests/test_tool_envelope_and_loop_breaker.py`](backend/tests/test_tool_envelope_and_loop_breaker.py).

---

## [1.3.0] — 2026-12-03

### Added
- **Dynamic Shape Detection, 64-Aligned Percentile Bucketing & Recompilation Tracker (`backend/app/dynamic_shapes.py`)**:
  - Implemented Clean-Room PyTorch / CUDA / LLM dynamic-shape optimization suite inspired by Intel Habana's Dynamic Shapes methodology:
    1. `analyze_sequence_dynamicity()` — profiles unique `(batch, seq_len)` shapes, `drop_last=False` tail-batch recompilations, and naive static max-padding FLOP waste.
    2. `compute_sequence_buckets()` — builds 64-token CUDA Tensor-Core / FlashAttention-aligned percentile buckets and simulates length-grouped batching (`recompilation_reduction_pct` & `bucketed_pad_waste_ratio`).
    3. `scan_python_dynamic_ops()` — static AST detector flagging boolean mask indexing (`x[x > 0]`), `nonzero`, `unique`, `masked_select`, `argwhere`, `.item()`/`.tolist()` sync graph breaks inside `forward()`, and `DataLoader` calls missing `drop_last=True`, with static `torch.where` remedies.
    4. `ShapeRecompilationTracker` — runtime forward-hook & shape-trace profiler separating input-driven recompilations from suspected dynamic ops (`new_in=False, new_out=True`).
    5. `snap_ollama_ctx_bucket()` & `snap_image_resolution_bucket()` — prevents GPU KV-cache runner reallocation ping-pong (`OLLAMA_CTX_BUCKET_FLOOR`) and snaps UNet image resolutions to standard 64-aligned buckets + persistent `TORCHINDUCTOR_CACHE_DIR`.
  - Exposed `lora_studio.analyze_dynamicity`, `lora_studio.bucket_dataset`, and `lora_studio.scan_dynamic_ops` across FastAPI, Web Studio (`frontend/tools.js`), and Qt Control Center (`desktop/tool_forms.json`, `285` forms), and added `--group_by_length --dataloader_drop_last` + `TORCHINDUCTOR_CACHE_DIR` to `lora_studio.generate_training_plan`.
  - Added unit test suite [`backend/tests/test_dynamic_shapes.py`](backend/tests/test_dynamic_shapes.py).

---

## [1.2.9] — 2026-12-03

### Added
- **Multi-Step SSE Tool-Calling Agent Endpoint (`backend/app/agent_sse.py`, `frontend/nginx.conf`)**:
  - Added `POST /api/agent/stream` (`media_type="text/event-stream"`, `Cache-Control: no-cache`, `Connection: keep-alive`, `X-Accel-Buffering: no`) streaming `step_start`, `tool_call`, `tool_result`, live incremental `token` chunks, `final_answer`, `error`, and `done` events.
  - Integrated all 7 local read-only chat tools plus `search_docs` (documents + semantic memory RAG lookup) and `calculate_vram_usage` (`q8_0` / `fp16` / `q4_0` KV cache & GPU budget estimator), multi-turn `session_id` persistence, duplicate-call loop protection, SSE `: keep-alive` comments, and clean `asyncio.CancelledError` client-disconnect cancellation.
  - Added unbuffered Nginx `location = /api/agent/stream` proxy block (`proxy_buffering off; proxy_cache off;`) and unit test suite [`backend/tests/test_agent_sse_stream.py`](backend/tests/test_agent_sse_stream.py).

---

## [1.2.8] — 2026-12-03

### Added
- **8 GB VRAM Ollama Runtime & Modelfile Profiles (`docker-compose.yml`, `packaging/ollama/*`)**:
  - Enabled `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`, `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_MAX_LOADED_MODELS=1`, and `OLLAMA_KEEP_ALIVE=15m` in `docker-compose.yml` so 7B Q4_K_M models with 8K–16K KV cache stay `100% GPU` on 8 GB VRAM GPUs (RTX 4060 Laptop / Dell G15) without CPU RAM spillover.
  - Added three native-template-preserving `Modelfile` profiles (`Modelfile.fast` → `qwen2.5-fast:7b`, `Modelfile.rag-coder` → `qwen2.5-rag-coder:7b`, `Modelfile.tool-agent` → `qwen2.5-tool-agent:7b`) and automated builder [`packaging/ollama/Register-OllamaProfiles.ps1`](packaging/ollama/Register-OllamaProfiles.ps1).
- **Deterministic Tool-Calling & Loop Guards (`backend/app/plugins/ollama.py`, `backend/app/chat_planning.py`, `backend/app/chat_tools.py`)**:
  - Added validated `temperature`, `top_p`, `repeat_penalty`, `num_keep`, and `num_gpu` option forwarding to `OllamaPlugin`.
  - Pinned `temperature=0.0` and `num_keep=512` across `propose_tool` and `complete_with_read_only_tools`, added JSON-string `function.arguments` parsing, and added a duplicate `(tool_name, arguments)` cycle breaker in `complete_with_read_only_tools`.
  - Added unit test suite [`backend/tests/test_ollama_vram_and_tool_loop.py`](backend/tests/test_ollama_vram_and_tool_loop.py).

---

## [1.2.7] — 2026-12-03

### Added
- **Multi-File Desktop Agent Progress Ledger & Completion Gate (`desktop/chat_agent.py`, `desktop/windows_host.py`)**:
  - Added Windows Desktop placeholder/shortcut path normalization (`_normalize_user_folder_path`) resolving `~\Desktop`, `%USERPROFILE%\Desktop`, `$env:USERPROFILE\Desktop`, `Desktop\...`, `Masaüstü\...`, and non-existent placeholder user paths (`C:\Users\YourUsername\Desktop\...`) to the real `Path.home() / "Desktop"`.
  - Added multi-file `DesktopApiClient` step-budget expansion (`program_step_limit`), per-step completed folder/file progress ledger (`created_host_dirs`, `written_host_files`), and missing-filename completion gate so 7B local models (`qwen2.5-coder:7b`) reliably create target folders and all requested files in one turn without duplicate calls or premature termination.
  - Returned canonical `path` and `bytes` metadata from `WindowsHost.apply("file_write")` / `file_delete`.
- **Loopback CSRF, `/api/a2a` Content-Type & `API_BEARER_TOKEN` Hardening (`backend/app/main.py`, `desktop/windows_host.py`)**:
  - Added `loopback_csrf_and_api_token_guard` HTTP middleware blocking cross-origin browser `Origin` headers (`403`) on state-changing `/api/*` and `/v1/*` requests (with configurable `DEEPPANDA_ALLOWED_ORIGINS`) and enforcing constant-time `API_BEARER_TOKEN` authentication (`401`) when configured.
  - Enforced strict `Content-Type: application/json` (`415`) on `POST /api/a2a` to prevent browser `text/plain` simple-request CSRF smuggling.
  - Hardened `WindowsHost._target()` against silent persistence/autorun paths (`.git`, `.hg`, `.svn`, `.vscode`, `.idea`, `.cursor`, `.claude`), `PUBLIC` folder writes, and shortcut/scriptlet suffixes (`.lnk`, `.url`, `.scf`, `.hta`, `.scr`, `.pif`, `.cpl`, `.pth`).
  - Added unit test suite [`backend/tests/test_live_agent_and_csrf_guards.py`](backend/tests/test_live_agent_and_csrf_guards.py).

### Fixed
- **False `HTTP 502` on Action Requests (`backend/app/plugins/intent_router.py`, `backend/app/main.py`)**:
  - Normalized `requires_local_tools = False` on `action_request` intents that do not query local model/workflow/job/codegraph metadata, and prevented 0-tool completions from raising a false `502` error.
- **Windows Default `WORKSPACE_ROOT` (`backend/app/plugins/workspace.py`)**:
  - Defaulted `WORKSPACE_ROOT` fallback to `REPO_ROOT` on Windows when unset instead of Unix `"/workspace"`.

---

## [1.2.6] — 2026-12-03

### Added
- **OpenAI-Compatible Local IDE Bridge (`backend/app/openai_compat.py`)**:
  - Exposed `GET /v1/models` and `POST /v1/chat/completions` (supporting both JSON and SSE `stream: true` `data: [DONE]`, plus `deeppanda-auto` area-aware routing) on `127.0.0.1:8787/v1` and Nginx `127.0.0.1:8788/v1` for VS Code Continue, Cline, Cursor, and OpenAI SDK clients.
- **Ed25519 Signed Release Updater (`backend/app/plugins/updater.py` & `tools/deeppanda_update_publisher.py`)**:
  - Ported and hardened legacy `UpdateService` as plugin `updater` (`status`, `verify_manifest`, `check_remote` with HTTPS + SSRF validation, `verify_installer_file` SHA-256 check, and approval-gated `configure`) plus vendor CLI `deeppanda_update_publisher.py` (`init-keys`, `sign-manifest`, `verify-manifest`).
- **Controlled License Device Transfer (`tools/deeppanda_keygen.py transfer`)**:
  - Added `transfer_license()` and CLI `transfer` subcommand preserving exact original `issued_at`/`expires_at` (zero free duration extension), rejecting expired/universal/same-device transfers, and appending audit records to `license_transfers.csv`.
- **Seed SFT Datasets & Architectural Decision Cards**:
  - Imported PII-sanitized `offline_agent_tasks_500.jsonl` (`480` records), `offline_agent_tasks.jsonl` (`24` records), `integration_corrections.jsonl` (`3` records), and `quality_eval_cases.jsonl` into `backend/app/resources/datasets/` with `lora_studio.import_seed_dataset`, plus 12 open-source architecture decision cards under `docs/decision-notes/`.

### Fixed
- **Cross-Platform `AI_DATA_DIR` / `MODELS_DIR` Resolution (`backend/app/data_paths.py`)**:
  - Replaced all 42 bare `"/data"`, `"/models"`, and `"/runtimes"` defaults across `backend/app` with `resolve_ai_data_dir()`, `resolve_models_dir()`, and `resolve_runtimes_dir()`, preventing stray `C:\data` and `F:\data` drive-root writes on Windows Standalone, CLI, and test runs.

### Changed
- Consolidated all merged Dependabot dependency updates (`fastapi>=0.165.0`, `httpx>=0.29.0`, `playwright>=1.65.2`, `PySide6>=6.12.0`, `uvicorn>=0.54.0`, `sqlglot>=30.35.0`, MCP servers, Nginx, and GitHub Actions), relocated `99.79 GiB` local model weights (`piper-voices`, `tiny-sd`, `text-to-video-ms-1.7b`, `Qwen3.5-35B-A3B-GGUF`, `Qwen3.6-35B-A3B`) into `models/`, rebuilt Docker `api`/`web` images, signed `v1.2.6` Windows binaries, and upgraded `%LOCALAPPDATA%\Programs\DeepPanda` to `1.2.6`.

---

## [1.2.5] — 2026-11-30

### Added
- **Hardened GitHub Actions CI/CD & Release Automation**:
  - Upgraded [`.github/workflows/ci.yml`](.github/workflows/ci.yml) with full-repository `ruff check --select F,E9,B`, Bandit SAST (`-lll` zero-HIGH gate), `pip-audit` manifest checks (`backend/requirements.txt` & `desktop/requirements.txt`), `hadolint` Dockerfile checks, and full `desktop/requirements.txt` Qt test dependencies.
  - Added [`.github/dependabot.yml`](.github/dependabot.yml) for weekly automated updates across `pip` (`backend`, `desktop`), `npm` (`tools`), `docker` (`backend`, `frontend`), and `github-actions`.
  - Added [`.github/workflows/release.yml`](.github/workflows/release.yml) to compile `DeepPanda-Setup.exe` + `DeepPanda-Setup.sha256` on `windows-latest` and publish GitHub Releases automatically on `v*.*.*` tags.
- **Local Git Pre-Commit Guard (`tools/git_guard.py`)**:
  - Blocks accidental commits of `.env*`, private keys, runtime settings, archives/binaries `> 10 MiB`, leaked API tokens (`ghp_`, `github_pat_`, `sk-`, `AIza`, `AKIA`, PEM private keys), Python AST syntax errors, misplaced `from __future__ import`, side-effect imports in `backend/app/plugins/__init__.py`, and Ruff `F,E9,B` violations.
  - Added unit test suite [`backend/tests/test_git_guard.py`](backend/tests/test_git_guard.py) and installed `.git/hooks/pre-commit`.
- **Authenticated AES-256-GCM Backup & Restore Utility (`tools/backup_ai_data.py`)**:
  - Atomic online SQLite WAL snapshots (`sqlite3.Connection.backup`), PBKDF2-HMAC-SHA256 (`600,000` iterations) + AES-256-GCM authenticated `.dpbak` archives, per-file SHA-256 `manifest.json`, outer `.sha256` verification, path-traversal safe restore, and `--keep N` retention rotation.
  - Added Windows Task Scheduler helper [`packaging/windows/Register-EncryptedBackupTask.ps1`](packaging/windows/Register-EncryptedBackupTask.ps1) and unit test suite [`backend/tests/test_backup_ai_data.py`](backend/tests/test_backup_ai_data.py).
- **Live Browser Playwright E2E Regression Suite (`backend/tests/test_live_web_e2e.py` / `tools/e2e-web-studio.mjs`)**:
  - End-to-end headless Chromium verification against Web Studio (`index.html`), PE Binary Lab (`pe-lab.html`), and SaaS Customer Portal (`portal.html`) covering CSP headers, multi-turn API/chat wiring, binary static analysis upload, and SaaS registration/login/license lifecycle.

### Changed
- Bumped Windows installer manifest version to `1.2.5`, rebuilt and Authenticode-signed all 5 Windows executables (`DeepPanda.exe`, `DeepPanda-Web.exe`, `DeepPanda-CLI.exe`, `DeepPanda-License-Studio.exe`, `DeepPanda-Setup.exe`), and upgraded the local `%LOCALAPPDATA%\Programs\DeepPanda` installation from `1.2.0` to `1.2.5`.

---

## [1.2.4] — 2026-11-30

### Added
- Created root Authenticode signing helper [`Sign-Installer.ps1`](Sign-Installer.ps1) wrapping `packaging/windows/Manage-SigningAndStartup.ps1` and bundled it inside `DeepPanda-Setup.exe`.
- Created [`PROJECT_AUDIT_LOG.md`](PROJECT_AUDIT_LOG.md) consolidating release audit history, remediation metrics, open advisories, and roadmap items.
- Added standalone `pip-audit -r` JSON reports for `backend/requirements.txt` and `desktop/requirements.txt` under `security_reports/`.

### Changed
- Updated [`INSTALL.md`](INSTALL.md), [`README.md`](README.md), [`SECURITY_SCAN_REPORT.md`](SECURITY_SCAN_REPORT.md), and [`docs/DEVELOPER_NOTES.md`](docs/DEVELOPER_NOTES.md) with `--no-cache` Docker build, signing, and test verification procedures.

---

## [1.2.3] — 2026-11-30

### Security
- Pinned `backend/Dockerfile` base image to exact patch release `FROM python:3.12.16-slim-trixie` (matching pinned `FROM nginx:1.30.7-alpine3.24-slim` in `frontend/Dockerfile`), achieving `0` Hadolint warnings.
- Raised minimum version floors across [`backend/requirements.txt`](backend/requirements.txt) and [`desktop/requirements.txt`](desktop/requirements.txt) (`cryptography>=44.0.1`, `Pillow>=11.1`, `pypdf>=6.9`, `fastapi>=0.128`, `httpx>=0.28.1`, `PyYAML>=6.0.2`, `PySide6>=6.8`, `pytest>=8.3,<10`).
- Rebuilt live Docker `api` and `web` images (`0` container `pip-audit` vulnerabilities across `104` installed packages).
- Fixed `Get-TargetBinaries` in [`packaging/windows/Manage-SigningAndStartup.ps1`](packaging/windows/Manage-SigningAndStartup.ps1) and signed all 5 Windows `.exe` binaries (`0` unsigned executables).

---

## [1.2.2] — 2026-11-30

### Security
- Completed a full line-by-line security & reliability audit across all 385 tracked repository files, resolving **108 findings** (`8 CRITICAL`, `43 HIGH`, `42 MEDIUM`, `15 LOW`):
  - **In-Gateway RBAC & Public Web Mode**: Enforced `ADMIN_ONLY_PLUGINS`, `ADMIN_ONLY_ACTIONS`, and `DEEPPANDA_PUBLIC_WEB_MODE` inside `PluginGateway.invoke()` (`backend/app/plugins/gateway.py`) so internal callers cannot bypass HTTP-level checks.
  - **Multi-Tenant Isolation**: Enforced `owner_user_id` scoping across `memory`, `assets`, `jobs`, `knowledge`, `agentic_core`, `autonomous_runner`, `agent_harness`, `multi_agent`, and `notifications`.
  - **Middleware Order & Proxy Hardening**: Fixed FastAPI LIFO middleware registration so `saas_jwt_enforcement` sets `current_tenant_user_id` before `distributed_rate_limit_middleware` runs; gated `X-Forwarded-For` behind `DEEPPANDA_TRUSTED_PROXIES`.
  - **Subprocess & AST Sandboxing**: Blocked `os`, `sys`, `subprocess`, `socket`, `ctypes`, `importlib`, and dunder attribute chains in AST validators; isolated child Python invocations with `-I` and sanitized environment variables.
  - **SSRF, Path & Database Hardening**: Added DNS/IP private-range blocks on outbound HTTP calls; blocked Windows ADS, trailing dot/space, `8.3` short names, and NTFS junctions; disabled DuckDB `enable_external_access` and SQLite `trusted_schema`.
  - **Desktop & Frontend Hardening**: Scoped GitHub MCP tokens exclusivamente to the `github` MCP server, gated external MCP configs behind user confirmation, added Node SHA-256 verification, added `Content-Security-Policy` headers in Nginx, moved SaaS Portal JWT to `sessionStorage`, and synced `desktop/tool_forms.json` (`43` groups, `280` forms).
- Removed accidentally tracked `_arsiv/_kurtarma-arsivi.zip` from Git index (`git rm --cached`) while preserving the local archive on disk.
- Upgraded `rea-agents` in `tools/` from `6.8.0` to `6.10.1` (`0` critical / `0` high `npm audit` findings).

---

## [1.2.1] — 2026-11-29

### Security & Stability
- Initial multi-plugin hardening pass across authentication, license verification, rate limiting, and documentation baseline (`SECURITY_SCAN_REPORT.md`, `INSTALL.md`).

---

## [1.2.0] — 2026-11-29

### Added
- Packaged standalone Windows setup installer (`DeepPanda-Setup.exe`) with embedded SHA-256 verified payload, isolated Python `3.12.10` runtime, Qt Desktop Control Center (`DeepPanda.exe`), Web Studio launcher (`DeepPanda-Web.exe`), and CLI launcher (`DeepPanda-CLI.exe`).
- Expanded plugin gateway to `59` modular plugins, `5` local MCP servers (`331` tools), PE Binary Lab (`pe-lab.html`), and SaaS Customer Portal (`portal.html`).

---

## [1.0.0] — 2026-11-07

### Added
- Baseline **DeepPanda AI Next** architecture combining FastAPI plugin backend, Qdrant vector store, Redis cache, Ollama local LLM runtime, Nginx Web Studio frontend, Graphify local knowledge graph, and PySide6 desktop client.
