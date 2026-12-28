# AI Invoice Checker — Project Plan

A simple, student-friendly portfolio project that extracts data from typed PDF invoices using an LLM, verifies them against Purchase Order (PO) and delivery records using pure Python (`Decimal`), holds mismatches with clear reasons, and pauses for mandatory human approval or rejection with LangGraph.

## Guiding Rules
- **Simple, explainable code**: small files, clear names, short functions, helpful docstrings.
- **Python does the math & rules**: the LLM only extracts structured data from PDF text.
- **Use `Decimal` for all money**: never use `float` for prices, totals, or comparisons.
- **Never auto-approve**: every invoice pauses at a human review step (`interrupt()`).
- **Secrets stay local**: model name and API key come from `.env` (git-ignored).
- **Honest testing**: unit tests use a fake model; eval results come only from running the real model against `expected.json`.

---

## Phases

### Phase 1: Project Setup & Data Models — `[done]`
- [x] Initialize Git repository and create `.gitignore` (includes `.env`, `.venv/`, SQLite DBs)
- [x] Create `.env.example` and `requirements.txt`
- [x] Set up Python virtual environment (`.venv`) and install dependencies
- [x] Create `src/config.py` (loads `.env` settings safely)
- [x] Create `src/models.py` (Pydantic models for invoices, line items, POs, deliveries, check results using `Decimal`)
- [x] Add unit tests in `tests/test_models.py`, run `pytest`, update `PLAN.md`, and commit

### Phase 2: Database, Seed Data & Audit Logging — `[done]`
- [x] Create `src/db.py` (SQLite schema for POs, PO items, deliveries, invoices, invoice items, and audit logs)
- [x] Create `src/seed.py` (idempotent seed data with realistic POs and delivery records)
- [x] Include helper to sum quantities already billed on earlier non-rejected invoices for the same PO item
- [x] Require a written reason when approving a held invoice, and save it in the invoice record and audit log
- [x] Add helper functions to save/load invoices, search history, compute dashboard counts, and record audit logs
- [x] Add unit tests in `tests/test_db.py`, run `pytest`, update `PLAN.md`, and commit

### Phase 3: 20 Sample PDF Invoices & `expected.json` — `[done]`
- [x] Create `scripts/generate_sample_invoices.py` to generate 20 clean, typed PDF invoices in `sample_invoices/`
- [x] Cover every single check: valid invoices, PO not found, supplier mismatch, price mismatch, billed qty > delivered (including cumulative qty from an earlier non-rejected invoice), item not on PO, wrong total, duplicate invoice, unreadable/missing required field, and multi-issue invoices (20 total)
- [x] Save ground-truth expected extracted fields and expected check outcomes in `expected.json` (in fixed processing order)
- [x] Add unit tests in `tests/test_samples.py` confirming PDFs exist and are readable by `pdfplumber`, run `pytest`, update `PLAN.md`, and commit

### Phase 4: PDF Reader, LLM Extractor & Rule Checker — `[in_progress]`
- [x] Create `src/pdf_reader.py` (`pdfplumber` text extraction with friendly errors)
- [x] Create `src/extractor.py` (LangChain `init_chat_model` + `with_structured_output`, supporting a fake model for unit tests)
- [x] Create `src/checker.py` (pure Python 3-way match using `Decimal` for all 8 hold conditions, including cumulative billed qty on earlier non-rejected invoices)
- [x] Add unit tests in `tests/test_checker.py` and `tests/test_extractor.py` using a fake model against all 20 scenarios and cumulative billing
- [ ] Ask user to add their API key to `.env`, then try the real model on 3 sample invoices to catch extraction problems early
- [x] Run `pytest`, fix failures, update `PLAN.md`, and commit

### Phase 5: LangGraph Workflow (SQLite Checkpointer & Human Interrupt) — `[pending]`
- [ ] Create `src/workflow.py` using `StateGraph`, `SqliteSaver`, `interrupt()`, and `Command(resume=...)`
- [ ] Require a written reason when a human approves a held invoice and log it in `audit_logs`
- [ ] Log every workflow node and human decision to SQLite `audit_logs`
- [ ] Keep side effects safe under LangGraph interrupt re-execution
- [ ] Add unit tests in `tests/test_workflow.py` (pause, inspect interrupt, approve ready, require reason to approve held, reject, persistence across graph instances, never auto-approve)
- [ ] Run `pytest`, fix failures, update `PLAN.md`, and commit

### Phase 6: Streamlit UI (Custom Light & Dark Theme) — `[pending]`
- [ ] Create `.streamlit/config.toml` with custom `[theme.light]` and `[theme.dark]` palettes and readable typography
- [ ] Create `app.py` using `st.navigation` and `st.Page`
- [ ] Create `src/ui.py` for shared theme-aware styles, green/red status badges, empty states, and comparison highlights
- [ ] Create views: `views/dashboard.py`, `views/check_invoice.py` (with required reason box when approving a held invoice), `views/history.py`, `views/accuracy.py`
- [ ] Add smoke tests for UI helpers and verify Streamlit starts cleanly without errors
- [ ] Run `pytest`, update `PLAN.md`, and commit

### Phase 7: Real-Model Eval Script & Documentation — `[pending]`
- [ ] Create `scripts/run_eval.py` using a fresh temporary SQLite database and fixed invoice order so duplicate and earlier-billing cases are repeatable; save `data/eval_results.json`
- [ ] Run eval with the real model against `sample_invoices/` and `expected.json` (never invent results)
- [ ] Write `README.md` (setup, run steps, Mermaid architecture diagram)
- [ ] Write `LEARN.md` (what each file does, why, and 10 interview questions)
- [ ] Run full test suite, update `PLAN.md`, commit, and present an honest summary of what works, what is untested, and what is left
