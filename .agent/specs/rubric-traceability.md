# AgentOps Architecture Traceability Matrix

Canonical agent specification: [`../../.agents-cli-spec.md`](../../.agents-cli-spec.md)

This document maps each AgentOps engineering capability to its implementation module, verification test, and Terraform/CI check in **ChronicleForge**.

| # | Category | Capability | Implementation | Verification |
|---|---|---|---|---|
| 1 | Tool & Interface Design | Comprehensive Tool Docstrings | Detailed Google-style docstrings on every tool & parameter in `app/tools.py` | Contract test inspecting tool docstrings & parameter docs |
| 2 | Tool & Interface Design | Descriptive Naming | Specific verb-noun names (`roll_tabletop_dice`, `retrieve_campaign_lore`, `get_character_sheet`, `update_character_inventory_or_hp`, `record_faction_reputation_shift`, `execute_character_permadeath`, `trigger_world_cataclysm`) | Code review & tool registry test |
| 3 | Tool & Interface Design | Explicit JSON Schemas | Strict Pydantic v2 input/output models (`extra="forbid"`, `Literal`, bounds) in `app/schemas.py` | `pytest` schema validation & JSON schema export tests |
| 4 | Tool & Interface Design | Guided Error Handling | Structured `{status, data, recovery_hint}` returns for invalid dice, unknown character IDs, and lethal HP thresholds | `pytest` error recovery tests + `agents-cli eval` |
| 5 | Context & Memory | Robust System Instructions | Formal *Elderglen* Campaign Constitution in `app/prompts.py` for Coordinator & Specialists | Prompt unit check + `agents-cli eval` |
| 6 | Context & Memory | History Compaction | ADK `EventsCompactionConfig` backed by Flash summarizer in `app/agent.py` | Unit/config test verifying compaction config |
| 7 | Context & Memory | Persistent Session State | Vertex AI Agent Runtime Sessions + Firestore + Vertex AI Search (SQLite + FTS5 local fallbacks) in `app/storage/` | `pytest` persistence across restarts + Terraform config |
| 8 | Context & Memory | Async Memory Operations | Non-blocking `asyncio.create_task` memory consolidation plugin (`AsyncMemoryConsolidationPlugin`) writing scrubbed summaries to Memory Bank | `pytest` verifying non-blocking background execution |
| 9 | Orchestration & Logic | Multi-Agent Patterns | Coordinator (`chronicle_coordinator`) + 2 Specialists (`rules_referee_agent`, `narrative_architect_agent`) in ADK | `agents-cli eval` trajectory checks |
| 10 | Orchestration & Logic | Strategic Model Routing | `FAST_MODEL` (Gemini Flash) for Coordinator & RulesReferee; `PLANNING_MODEL` (Gemini Pro) for NarrativeArchitect | Unit test asserting distinct Flash/Pro model configs + eval |
| 11 | Orchestration & Logic | Guardrails & Policy Plugins | Runner-wide `SafetyAndCanonGuardrailPlugin` (`BasePlugin`) with input jailbreak block, `[DM_SECRET]` stripping, and Flash self-eval check | `pytest` plugin tests + `agents-cli eval` adversarial cases |
| 12 | Orchestration & Logic | Human-in-the-Loop Hooks | ADK `ToolContext.request_confirmation(...)` gating `execute_character_permadeath` and `trigger_world_cataclysm` | `pytest` pause/reject/approve tests + `agents-cli eval` |
| 13 | Observability & Tracing | Structured JSON Logging | Cloud Logging-compatible JSON logger (`app/observability/logging.py`), zero `print()` statements | `pytest` asserting valid JSON log schema |
| 14 | Observability & Tracing | Intent vs. Outcome Capture | `ObservabilityAndTracingPlugin` logging paired `tool_intent` (`before_tool`) and `tool_outcome` (`after_tool`/`on_tool_error`) | `pytest` asserting paired intent/outcome log records |
| 15 | Observability & Tracing | Distributed Tracing | OpenTelemetry SDK + Cloud Trace / OTLP exporter linking `turn -> coordinator -> sub_agent -> tool -> async_memory` spans | `pytest` with `InMemorySpanExporter` verifying parent-child spans |
| 16 | Observability & Tracing | PII Redaction | `PIIRedactor` (Google Cloud DLP + local regex/Luhn fallback) scrubbing logs, OTel spans, and async memory payloads | `pytest` asserting zero leaked emails/phones/SSNs/cards |
| 17 | Infrastructure & CI/CD | Automated Evaluation Suites | Golden eval dataset & thresholds under `tests/eval/` run via `agents-cli eval run` and GitHub Actions | `agents-cli eval run` + PR CI workflow |
| 18 | Infrastructure & CI/CD | Infrastructure as Code | `agents-cli` scaffold + Terraform IaC (`deployment/terraform/`) for Agent Runtime, Firestore, Vertex AI Search, DLP, Trace, Secret Manager | `terraform validate` in CI |
| 19 | Infrastructure & CI/CD | Secure Secret Management | `SecretManagerStore` (`google-cloud-secret-manager`) + Terraform secret/IAM + zero hardcoded keys | `pytest` secret loader test + secret-scan check |
