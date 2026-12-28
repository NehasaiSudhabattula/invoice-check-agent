# AI Invoice Checker

A clean, student-friendly portfolio project that reads typed PDF invoices with an LLM, verifies them against Purchase Order (PO) and delivery records using pure Python (`Decimal` math), holds mismatches with clear reasons, and pauses for mandatory human approval using LangGraph.

## Features
- **Structured LLM extraction**: Uses `pdfplumber` + LangChain (`init_chat_model` + `with_structured_output`) to pull supplier, invoice number, PO number, line items (name, quantity, unit price), and total.
- **Pure Python 3-way match**: The LLM **never** does math or approves invoices. Python checks all 8 hold conditions using `Decimal`:
  1. Missing or unreadable required field (`missing_field`)
  2. Duplicate invoice number (`duplicate_invoice`)
  3. PO not found (`po_not_found`)
  4. Supplier mismatch (`supplier_mismatch`)
  5. Item not on PO (`item_not_on_po`)
  6. Unit price differs from PO (`price_mismatch`)
  7. Billed quantity exceeds delivered — including **earlier non-rejected invoices** for the same PO item (`qty_exceeds_delivered`)
  8. Wrong invoice total (`wrong_total`)
- **Mandatory human-in-the-loop**: LangGraph `StateGraph` with `SqliteSaver` checkpointer pauses every invoice at `interrupt()` — never auto-approves. Approving a **HELD** invoice requires a written reason.
- **Full audit trail**: Every step and human decision is saved in SQLite (`audit_logs`).
- **Streamlit UI (Light & Dark mode)**: Dashboard, Check Invoice (side-by-side comparison + mismatch highlights + green/red badges), History (searchable table + audit trail), and Accuracy (real-model evaluation results).

## Architecture Diagram

```mermaid
flowchart LR
    U[User uploads PDF] --> P[pdfplumber text extraction]
    P --> G1[LangGraph: extract_fields]
    G1 --> LLM["LLM (via .env)<br/>Structured Output Only"]
    LLM --> G2[LangGraph: check_rules]
    G2 --> DB[("SQLite DB<br/>POs, Deliveries, Invoices")]
    G2 --> G3[LangGraph: save_for_review]
    G3 --> DB
    G3 --> G4["LangGraph: human_review<br/>interrupt() + SqliteSaver"]
    G4 -->|Human Approve / Reject<br/>reason required if HELD| G5[LangGraph: record_decision]
    G5 --> DB
    DB --> UI[Streamlit UI<br/>Dashboard · Check · History · Accuracy]
```

## Setup

1. **Create and activate a virtual environment** (Windows PowerShell):
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. **Configure your model and API key**:
   Copy `.env.example` to `.env` and fill in your values (never commit `.env`!):
   ```env
   MODEL_NAME=groq:openai/gpt-oss-120b
   API_KEY=your-api-key-here
   ```
   Supported provider examples: `groq:...`, `openai:...`, `google_genai:...`, `anthropic:...`.

3. **(Optional) Seed the SQLite database manually**:
   The app seeds POs and delivery records automatically on first launch, or you can run:
   ```powershell
   python -m src.seed
   ```

## How to Run

- **Start the Streamlit web app**:
  ```powershell
  streamlit run app.py
  ```
  Switch between Light and Dark mode via the top-right app menu (`⋮` → Settings).

- **Run unit tests** (uses a fake model — fast and free):
  ```powershell
  pytest -v
  ```

- **Run the real-model evaluation** (uses a fresh temporary DB in fixed order `01`–`20` and writes `data/eval_results.json` for the **Accuracy** page):
  ```powershell
  python scripts/run_eval.py
  ```

- **Regenerate the 20 sample PDF invoices and `expected.json`**:
  ```powershell
  python scripts/generate_sample_invoices.py
  ```

## Project Structure

```text
app.py                         # Streamlit entrypoint and sidebar navigation
.streamlit/config.toml         # Custom Light & Dark theme palettes
expected.json                  # Ground truth for all 20 sample invoices
sample_invoices/               # 20 generated typed PDF invoices (01..20)
src/
  config.py                    # Loads MODEL_NAME, API_KEY, and paths from .env
  models.py                    # Pydantic schemas using Decimal for money
  db.py                        # SQLite tables, queries, cumulative qty & audit logs
  seed.py                      # Idempotent seed POs and delivery records
  pdf_reader.py                # pdfplumber text extraction + friendly errors
  extractor.py                 # LangChain LLM structured output extractor
  checker.py                   # Pure Python 3-way matching (all 8 hold rules)
  workflow.py                  # LangGraph StateGraph + SqliteSaver + interrupt()
  ui.py                        # Shared theme-safe badges, styles & table highlights
views/
  dashboard.py                 # KPI cards, status chart, pending queue, seed POs
  check_invoice.py             # Upload, progress, comparison & Approve/Reject
  history.py                   # Searchable table and step-by-step audit trail
  accuracy.py                  # Real-model eval metrics from eval_results.json
scripts/
  generate_sample_invoices.py  # Creates 20 PDFs + expected.json
  test_real_extraction.py      # Quick 3-PDF live model smoke check
  run_eval.py                  # Repeatable 20-PDF eval using a fresh temp DB
tests/                         # pytest suite (models, db, samples, checker, extractor, workflow, ui)
```

For a beginner-friendly walkthrough of every file and 10 interview questions, see [LEARN.md](LEARN.md).
