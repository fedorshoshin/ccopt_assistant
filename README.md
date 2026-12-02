# CCOpt Assistant

An LLM assistant for contact-centre analytics. Pick a workgroup and a date
range, ask a question in plain English ("How did we do on service level last
week, and which agents were overloaded?"), then keep chatting about the
results.

The key design choice: **the model never sees raw rows.** pandas computes the
KPIs over *every* matching record, and the model gets a compact, documented
metrics object instead. Answers cover the whole date range, numbers are
calculated rather than guessed, and the prompt stays small however large the
tables get.

## How it works

```mermaid
flowchart LR
    UI[Web GUI<br/>gui.py] -->|HTTP| API[REST API<br/>ccopt_assistant.py]
    API --> M[metrics.py<br/>pandas KPIs]
    M --> CSV[(Interactions.csv<br/>UserStatus.csv)]
    API --> CB[context_builder<br/>metrics + history + summary]
    CB --> LLM[OpenAI Responses API]
    API --> DB[(PostgreSQL<br/>chats, messages, summaries)]
```

1. **`/analyze`** validates the filters, then `controllers/metrics.py` builds:
   - **queue KPIs**: offered, answered, abandoned, callback requests, answer
     and abandon rate, service level for up to three SLA thresholds, average
     speed of answer, wait and talk times
   - **an interval breakdown** at any granularity (daily by default)
   - **per-agent stats** from interactions (handled, talk time) and from agent
     status data (logged-in time, occupancy, missed calls)
   - **definitions and coverage**, so the model can explain how each number
     was calculated and how much data is behind it
2. The metrics are stored on the chat, so **`/chat`** follow-ups can still use
   them.
3. **Conversation memory** stays small:
   - the last few messages are always included
   - older messages are added when they share keywords with the question
   - every 20 messages a cheaper model updates a rolling summary of the chat

## Data

Put two CSV exports in `datatables/`. The folder is git-ignored so real data
never gets committed.

| File | One row per | Columns used |
|---|---|---|
| `Interactions.csv` | queue entry (transfer segment) | `InteractionId`, `OnDate`, `Workgroup`, `UserId`, `InteractionType`, `Direction`, `IsAnswered`, `IsAbandoned`, `IsTransferred`, `IsCallbackRequest`, `TimeInQueue`, `TalkTime`, `InQueueDateTime`, `AnsweredDateTime` |
| `UserStatus.csv` | agent × status × day | `UserId`, `OnDate`, `StatusGroup`, `TotalDuration`, `TotalCount`, `DisplayName` |

- Dates in `OnDate` are `dd/mm/yyyy` and durations are in seconds.
- Agents are matched across the two files by the part of `UserId` before the
  `@`.
- `tests/fixtures.py` contains a small synthetic example of both files.

## Running it

You need Python 3.11+ and PostgreSQL.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # set DATABASE_URL and OPENAI_API_KEY
python database/init_db.py      # create tables

python ccopt_assistant.py       # API on http://127.0.0.1:5000
python gui.py                   # GUI on http://127.0.0.1:5001
```

Set `FLASK_DEBUG=1` for debug mode. The GUI finds the API through
`CCOPT_API_BASE_URL` (default `http://localhost:5000`).

## API

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/analyze` | Compute KPIs for a workgroup and date range, then answer a question. Starts or continues a thread. |
| `POST` | `/chat` | Follow-up question in an existing thread. |
| `GET` | `/threads/<id>/messages` | Thread history. |
| `DELETE` | `/threads/<id>` | Delete a thread. |
| `GET` | `/health` | Liveness and whether an API key is configured. |

```json
POST /analyze
{
  "start_date": "01/10/2024",
  "end_date": "31/10/2024",
  "workgroup": "Support",
  "sla1": 30, "sla2": 60, "sla3": 120,
  "interval": 1440,
  "question": "Give an overview of service level and agent workload",
  "thread_id": null
}
```

Errors come back as `{"ok": false, "error": "..."}` with status 400 (invalid
input, including a list of workgroups that do have data in the range) or 404
(unknown thread).

## Project layout

```
ccopt_assistant.py     REST API
gui.py, templates/     Web GUI (Flask + Jinja)
controllers/
  metrics.py           CSV loading and KPI calculation
  context_builder.py   Prompt assembly: instructions, metrics, history, summary
  message_filter.py    Picks recent and relevant messages for context
  summarizer.py        Rolling conversation summary
  llm_client.py        OpenAI calls
  data_controller.py   Thin layer over the services
services/              Database operations per model
database/              SQLAlchemy models, session, table creation
tests/                 Unit tests with synthetic data
```

## Tests

```bash
python -m unittest discover -s tests -t .
```

The tests use synthetic CSVs with hand-checked expected values. The database
and OpenAI are mocked, so no services or API keys are needed.

## Tech

Python · Flask · pandas · SQLAlchemy · PostgreSQL · OpenAI Responses API
