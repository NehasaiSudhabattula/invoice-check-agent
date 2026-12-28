# LEARN.md — Understanding the AI Invoice Checker

This guide explains **what every file does, why it exists**, and gives you **10 interview questions with crisp answers** so you can explain the entire project confidently.

---

## 1. File-by-File Guide

### Root & Config
- **`app.py`**: The Streamlit entrypoint. It sets the page layout, seeds SQLite safely on first startup, applies shared CSS, and sets up the sidebar menu with `st.navigation` and `st.Page`.
- **`.streamlit/config.toml`**: Defines custom Light (`[theme.light]`) and Dark (`[theme.dark]`) color palettes, font, borders, and rounded corners so the whole app looks cohesive without heavy CSS hacks.
- **`.env.example` / `.env`**: Keeps `MODEL_NAME` and `API_KEY` out of source code. `.env` is listed in `.gitignore` so secrets never get committed to Git.
- **`expected.json`**: Ground-truth extracted data, expected status (`READY` or `HELD`), and expected hold reasons for all 20 sample PDFs in fixed sorted order. Never edited just to pass tests.
- **`PLAN.md`**: Our phase-by-phase build log.

### Core Logic (`src/`)
- **`src/config.py`**: Reads `.env` once using `python-dotenv` and returns a clean `Settings` dataclass. Changing LLM providers only requires editing `.env`, not Python code.
- **`src/models.py`**: Pydantic v2 models (`InvoiceItem`, `ExtractedInvoice`, `PurchaseOrder`, `DeliveryRecord`, `CheckIssue`, `LineComparison`, `CheckResult`). Uses **`Decimal`** instead of `float` for all money and quantities to avoid rounding bugs like `0.1 + 0.2 = 0.30000000000000004`.
- **`src/db.py`**: Manages 6 SQLite tables (`purchase_orders`, `po_items`, `deliveries`, `invoices`, `invoice_items`, `audit_logs`). Money and quantities are stored as `TEXT` and converted back to `Decimal`. Includes:
  - `get_previously_billed_qty(...)` — sums quantities from earlier **non-rejected** invoices for the same PO item.
  - `record_human_decision(...)` — enforces that approving a `HELD` invoice requires a written reason and saves it to `audit_logs`.
- **`src/seed.py`**: Inserts 6 realistic POs (`PO-1001` to `PO-1006`) and their delivery records (including partial deliveries). Safe to run repeatedly (idempotent).
- **`src/pdf_reader.py`**: Uses `pdfplumber` to read text from either a file path or uploaded bytes (`io.BytesIO`), raising friendly `PDFReadError` messages for empty, invalid, or image-only PDFs.
- **`src/extractor.py`**: Uses LangChain's `init_chat_model` + `with_structured_output(RawInvoiceSchema)`. Asks the LLM for numbers as **strings** (avoiding JSON-schema `Decimal`/float quirks across providers), then converts them to exact `Decimal` in `ExtractedInvoice`. Accepts an injectable fake model so unit tests run instantly and free.
- **`src/checker.py`**: Pure Python 3-way match (Invoice vs. PO vs. Deliveries). Zero LLM calls! Checks all 8 hold conditions (including cumulative quantity across earlier non-rejected invoices and repeated lines inside the same invoice) and returns `LineComparison` rows for the UI.
- **`src/workflow.py`**: Orchestrates the pipeline as a LangGraph `StateGraph` with `SqliteSaver` checkpointer:
  `extract_fields -> check_rules -> save_for_review -> human_review (interrupt!) -> record_decision`
  Side effects (`save_invoice_record` and `record_human_decision`) are placed **outside** the interrupted node so LangGraph re-running `human_review` on resume never writes duplicates.
- **`src/ui.py`**: Shared Streamlit styling helpers (theme-safe CSS using translucent RGBA tints, green/red/orange `st.badge` helpers, friendly empty states, currency/quantity formatters, and row highlighting for mismatched items).

### Streamlit Pages (`views/`)
- **`views/dashboard.py`**: Shows 5 KPI cards (`Total`, `Ready`, `Held`, `Approved`, `Rejected`), a transparent-background Altair bar chart, a waiting-for-review list, and an expandable table of reference POs & deliveries.
- **`views/check_invoice.py`**: Lets the user upload a PDF, watch 4 progress steps, inspect extracted data beside PO/delivery records with highlighted mismatches and green/red badges, and click **Approve** or **Reject** (enforcing a written reason when approving a `HELD` invoice). Also lets the user resume any earlier paused invoice from SQLite.
- **`views/history.py`**: Searchable table of all checked invoices plus the full chronological audit trail for any selected invoice.
- **`views/accuracy.py`**: Reads `data/eval_results.json` to display real-model Field Accuracy, Decision Accuracy, per-field bar chart, and per-invoice results — or a friendly empty state if eval hasn't been run yet.

### Scripts (`scripts/`)
- **`scripts/generate_sample_invoices.py`**: Uses ReportLab to create 20 typed PDF invoices (`01`–`20`) and writes `expected.json`.
- **`scripts/test_real_extraction.py`**: Fast early smoke test running the real LLM on 3 diverse PDFs (`01`, `14`, `17`).
- **`scripts/run_eval.py`**: Creates a **fresh temporary SQLite database**, seeds POs, runs all 20 PDFs in fixed sorted order with the real LLM, measures field & decision accuracy, and saves `data/eval_results.json`.

### Tests (`tests/`)
- Unit tests using a fake LLM model cover Pydantic/Decimal models, SQLite/seed/audit rules, sample PDF readability, all 20 checker scenarios (including cumulative billing & rejected earlier invoices), LangGraph pause/resume/override enforcement, and UI helper syntax/rendering.

---

## 2. Ten Interview Questions & Strong Answers

1. **Why didn't you let the LLM check the invoice math and approve it directly?**
   > LLMs are great at extracting structured fields from messy text, but unreliable at exact arithmetic and strict policy rules. Separating **extraction (LLM)** from **verification (pure Python + `Decimal`)** makes the business logic deterministic, testable, fast, and auditable.

2. **Why did you use `Decimal` instead of `float` for money?**
   > Binary floating-point cannot represent many base-10 decimals exactly (for example, `0.1 + 0.2 == 0.30000000000000004`). That breaks exact equality checks like catching a `$0.01` total error (`15_wrong_total_penny_off.pdf`). Storing money as `TEXT` in SQLite and using `Decimal` in Python keeps every cent exact.

3. **How do you prevent the LLM from having schema errors with `Decimal`?**
   > In `src/extractor.py`, the schema passed to `with_structured_output()` (`RawInvoiceSchema`) defines numeric fields as strings so the LLM simply copies the printed text (e.g., `"145.00"`). Then Pydantic converts those strings directly into `Decimal` inside `ExtractedInvoice`.

4. **How does LangGraph's `interrupt()` work, and why do you need `SqliteSaver`?**
   > `interrupt()` pauses graph execution and hands a payload to the caller (our Streamlit UI). `SqliteSaver` saves the exact checkpoint state under a `thread_id` in SQLite, so even if the user closes the browser or restarts the server, calling `Command(resume=...)` with the same `thread_id` picks up right where it paused.

5. **What is the subtle pitfall with `interrupt()` when a LangGraph node resumes?**
   > When resumed with `Command(resume=...)`, LangGraph **re-runs the interrupted node from the beginning**. So if database writes or emails sit above `interrupt()` in the same node, they execute twice. I avoided that by putting `save_invoice_record` in `save_for_review` (before the interrupt) and `record_human_decision` in its own node (after the interrupt).

6. **How do you handle partial deliveries billed across multiple invoices?**
   > Checking only the current invoice misses over-billing split across two bills. `get_previously_billed_qty()` sums quantities from earlier invoices for the same PO item where `human_decision != 'REJECTED'`. So if 6 docks were delivered, invoice `02` bills 4 (`READY`), and invoice `12` bills 3, Python catches `4 + 3 = 7 > 6` and holds it.

7. **Why do you validate the held-override reason *before* calling `Command(resume=...)`?**
   > If I allowed `Command(resume=...)` to run with an empty reason and only raised inside the graph node, the user could hit an awkward error mid-transition. Checking first inside `submit_human_decision()` keeps the graph cleanly paused at the interrupt until the human provides a written reason.

8. **How do you test an AI app reliably without spending API credits or getting flaky tests?**
   > Unit tests inject a tiny `FakeChatModel` supporting `with_structured_output()`, testing all 20 ground-truth scenarios, database logic, and LangGraph pause/resume deterministically in seconds. Separately, `scripts/run_eval.py` tests the **real** model end-to-end against `expected.json` and records real accuracy metrics.

9. **Why does `scripts/run_eval.py` use a fresh temporary database and a fixed order?**
   > Because two checks depend on earlier state: **duplicate invoice detection** (`16` duplicates `01`) and **cumulative quantity** (`12` builds on `02`, `20` builds on `06`). Using a fresh temp DB and sorted order (`01`–`20`) makes every eval run repeatable and never pollutes the app's own database.

10. **What are the main limitations of this project, and how would you scale it for production?**
    > Today it handles typed (text-layer) PDFs in USD, single-user local SQLite, and exact case-insensitive item matching. For production I would add OCR (vision/document AI) for scanned invoices, fuzzy/SKU item matching, PostgreSQL with row-level locking for concurrency, authentication/roles for approvers, and retry/rate-limit handling around LLM calls.
