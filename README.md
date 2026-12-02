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

## Quick start (Docker)

```bash
echo "OPENAI_API_KEY=sk-..." > .env
echo "GUI_SECRET_KEY=$(python3 -c 'import secrets; print(secrets.token_hex(32))')" >> .env
docker compose up --build
```

Open the GUI at <http://localhost:5001>. The API is at <http://localhost:5000>.

On first start the API container creates the database tables. If
`datatables/` has no CSVs, it also generates synthetic demo data, so you can
start asking questions straight away.

## Demo data

`scripts/generate_data.py` creates six weeks of fully synthetic data: invented
agents, `example.com` emails and fictional 555 phone numbers. It uses only the
Python standard library.

```bash
python scripts/generate_data.py                       # into datatables/
python scripts/generate_data.py --days 90 --seed 7 --force
```

The numbers come from a small queue simulation rather than random noise:
- contacts arrive by time of day and weekday
- each one waits for the next free agent (agents take lunch and spend time on
  wrap-up)
- callers hang up when their patience runs out

So service level, abandons and occupancy move together the way they do in a
real contact centre. Some patterns are built in for the assistant to find:

- **The default range is 03/03/2025–13/04/2025**, across four workgroups:
  Support, Billing, Sales and Onboarding.
- **Mondays are busiest**, and weekends have only one Support agent on shift.
- **Onboarding is understaffed**: it has one agent, a 25% abandon rate and the
  lowest service level.
- **31/03/2025 is an incident day**: Support volume doubles and service level
  drops sharply.

The script won't overwrite existing CSVs unless you pass `--force`.

## Data

Put two CSV exports in `datatables/`, or generate demo data as above. The
folder is git-ignored so real data never gets committed.

| File | One row per | Columns used |
|---|---|---|
| `Interactions.csv` | queue entry (transfer segment) | `InteractionId`, `OnDate`, `Workgroup`, `UserId`, `InteractionType`, `Direction`, `IsAnswered`, `IsAbandoned`, `IsTransferred`, `IsCallbackRequest`, `TimeInQueue`, `TalkTime`, `InQueueDateTime`, `AnsweredDateTime` |
| `UserStatus.csv` | agent × status × day | `UserId`, `OnDate`, `StatusGroup`, `TotalDuration`, `TotalCount`, `DisplayName` |

- Dates in `OnDate` are `dd/mm/yyyy` and durations are in seconds.
- Agents are matched across the two files by the part of `UserId` before the
  `@`.
- `tests/fixtures.py` contains a small synthetic example of both files.

## Running without Docker

You need Python 3.11+ and PostgreSQL.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # set DATABASE_URL, OPENAI_API_KEY, GUI_SECRET_KEY
python database/init_db.py      # create tables
python scripts/generate_data.py # demo data, if you have no CSVs of your own

python ccopt_assistant.py       # API on http://127.0.0.1:5000
python gui.py                   # GUI on http://127.0.0.1:5001
```

Optional settings:

| Variable | Purpose |
|---|---|
| `FLASK_DEBUG=1` | Debug mode for the API. |
| `SQL_ECHO=1` | Log every SQL statement. |
| `CCOPT_API_BASE_URL` | Where the GUI finds the API (default `http://localhost:5000`). |
| `GUI_HTTPS=1` | Set when the GUI is served over HTTPS, directly or behind a proxy. Marks the session cookie Secure. |
| `GUI_DEFAULT_START_DATE`, `GUI_DEFAULT_END_DATE`, `GUI_DEFAULT_WORKGROUP` | The GUI's analysis filters. By default it uses the data's full date range and the workgroup with the most incoming contacts. |

## Security

- **CSRF:** every POST to the GUI must carry a CSRF token (Flask-WTF
  `CSRFProtect`). That includes chat follow-ups and the JavaScript call that
  deletes a chat. The session cookie is `SameSite=Lax` as a second line of
  defence. A rejected token shows a "please send again" message instead of a
  bare error page.
- **`GUI_SECRET_KEY` is required.** It signs the session and tokens, and must
  be the same for every gunicorn worker.
- **HTTPS:** put a reverse proxy such as Caddy or nginx in front of the GUI
  and set `GUI_HTTPS=1`.
- **The REST API has no authentication.** Keep it on a private network and
  expose only the GUI.
- **Chats are shared.** There are no user accounts, so everyone who can open
  the GUI sees and can delete every chat. That's fine for a personal or team
  tool; add authentication before opening it to the public.

## API

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/analyze` | Compute KPIs for a workgroup and date range, then answer a question. Starts or continues a thread. |
| `POST` | `/chat` | Follow-up question in an existing thread. |
| `GET` | `/threads` | Recent threads, most recently active first, titled by their first question (`?limit=`, max 100). |
| `GET` | `/threads/<id>/messages` | Thread history. |
| `DELETE` | `/threads/<id>` | Delete a thread. |
| `GET` | `/health` | Liveness and whether an API key is configured. |

```json
POST /analyze
{
  "start_date": "03/03/2025",
  "end_date": "13/04/2025",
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
scripts/
  generate_data.py     Synthetic demo data (queue simulation)
  start_api.sh         Container entrypoint: tables, demo data, gunicorn
tests/                 Unit tests with synthetic data
Dockerfile, docker-compose.yml
```

## Tests

```bash
python -m unittest discover -s tests -t .
```

The tests use synthetic CSVs with hand-checked expected values, and check that
generated demo data works with the app. The database and OpenAI are mocked, so
no services or API keys are needed.

## Tech

Python · Flask · pandas · SQLAlchemy · PostgreSQL · OpenAI Responses API · Docker · gunicorn
