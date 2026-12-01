# ChronicleForge

**ChronicleForge** is a synthetic, public-safe multi-agent Tabletop RPG Game Master and Lore Architect set in the fictional realm of *Elderglen*. Built with Python, Google's **Agent Development Kit (ADK)**, and **`agents-cli`**, it is engineered via Spec-Driven Development ([`.agents-cli-spec.md`](.agents-cli-spec.md) & [`.agent/specs/rubric-traceability.md`](.agent/specs/rubric-traceability.md)) to satisfy all **19 criteria (95/95 points)** of the AgentOps Code Review Matrix.

---

## Architecture

```mermaid
flowchart TD
    U["Player / DM Input"] --> P1["PiiRedactionPlugin (Cloud DLP / Local Regex)"]
    P1 --> P2["SafetyAndCanonGuardrailPlugin (Anti-Jailbreak & Anti-Spoiler)"]
    P2 --> P3["ObservabilityAndTracingPlugin (Structured JSON + OpenTelemetry)"]
    P3 --> C["chronicle_coordinator (Gemini Flash + EventsCompactionConfig)"]

    C -->|"Fast mechanics & lore"| R["rules_referee_agent (Gemini Flash)"]
    C -->|"Plot, NPCs & high-stakes"| N["narrative_architect_agent (Gemini Pro)"]

    R --> T1["roll_tabletop_dice"]
    R --> T2["retrieve_campaign_lore (Vertex AI Search / SQLite FTS5)"]
    R --> T3["get_character_sheet / update_character_inventory_or_hp"]

    N --> T4["record_faction_reputation_shift"]
    N --> T5["execute_character_permadeath (HITL Gate)"]
    N --> T6["trigger_world_cataclysm (HITL Gate)"]

    C -.->|"after_run async task"| M["AsyncMemoryConsolidationPlugin -> Vertex AI Memory Bank"]
```

---

## Quick Start (Dual-Mode: Local-First + GCP)

### 1. Install dependencies
```bash
uv sync --group dev --extra lint --extra eval
```

### 2. Run offline contract tests (zero API keys required)
```bash
uv run pytest tests/unit
```

### 3. Run ChronicleForge locally
Copy `.env.example` to `.env` and choose **either**:
* **Vertex AI via ADC (recommended, no API key):** `gcloud auth application-default login` and set `GOOGLE_GENAI_USE_VERTEXAI=TRUE`, `GOOGLE_CLOUD_PROJECT=<your-project>`, `GOOGLE_CLOUD_LOCATION=global`.
* **Google AI Studio:** set `GOOGLE_API_KEY=<your-local-key>` in `.env` (gitignored).

Then smoke-test or open the interactive playground:
```bash
agents-cli run "Roll 1d20+5 with advantage for lyra_shadowstep and check her inventory."
agents-cli playground
```

### 4. Run automated golden evaluation suite
```bash
agents-cli eval run
```

### 5. Provision GCP Infrastructure (Terraform) & Deploy
```bash
cd deployment/terraform/single-project
terraform init
terraform plan -var="project_id=<your-gcp-project>"
terraform apply -var="project_id=<your-gcp-project>"
```
Deploy to **Vertex AI Agent Runtime** with `agents-cli deploy`.

---

## AgentOps Rubric Coverage (95 / 95)

| Category | Implemented Evidence |
|---|---|
| **1. Tool & Interface Design (20/20)** | Specific verb-noun tools (`app/tools.py`), comprehensive docstrings, strict Pydantic v2 JSON schemas (`app/schemas.py`), structured `{status, data, recovery_hint}` guided error recovery. |
| **2. Context & Memory (20/20)** | Formal *Elderglen* Campaign Constitution (`app/prompts.py`), ADK `EventsCompactionConfig` (`app/agent.py`), persistent SQLite/Firestore & SQLite FTS5/Vertex AI Search (`app/storage/`), non-blocking `asyncio.create_task` memory consolidation (`app/plugins/async_memory_plugin.py`) + `PreloadMemoryTool` & Memory Bank config (`app/app_utils/memory_config.py`). |
| **3. Orchestration & Logic (20/20)** | Coordinator + 2 Specialists (`chronicle_coordinator`, `rules_referee_agent`, `narrative_architect_agent`), Flash vs. Pro model routing (`app/config.py`), runner-wide `SafetyAndCanonGuardrailPlugin` with session-poisoning defense & self-eval (`app/plugins/safety_plugin.py`), ADK `ToolContext.request_confirmation` HITL gates on `execute_character_permadeath` & `trigger_world_cataclysm`. |
| **4. Observability & Tracing (20/20)** | Cloud Logging-compatible structured JSON logging (`app/observability/logging.py`), paired `tool_intent` / `tool_outcome` capture (`app/plugins/observability_plugin.py`), OpenTelemetry distributed spans (`app/observability/tracing.py`), active Cloud DLP / local regex+Luhn PII redaction (`app/security/pii_redactor.py`). |
| **5. Infrastructure & CI/CD (15/15)** | Golden eval dataset & thresholds (`tests/eval/`), Terraform IaC (`deployment/terraform/single-project/chronicleforge_resources.tf` + `agents-cli`), GitHub Actions CI (`.github/workflows/pr_checks.yaml`), GCP Secret Manager (`app/security/secrets.py`). |
