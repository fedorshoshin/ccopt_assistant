# CCOpt Assistant

**Ask your contact-centre data questions in plain English and get answers
grounded in every record, not a sample.**

Pick a workgroup and a date range, ask "How was service level, and which day
was the worst?", then keep the conversation going with follow-ups. Behind the
chat, pandas computes the KPIs and the model explains them. The model never
does arithmetic on raw rows.

![An answer about Support's service level, with the worst day identified](docs/screenshots/overview.png)

*Real `gpt-4.1` answers on the bundled synthetic data. Every figure in them
matches the computed metrics; see the [spot check](#does-the-model-get-the-numbers-right).*

## Highlights

- **Answers cover the whole dataset.** KPIs are computed over every matching
  record, and the prompt stays small no matter how much data is behind it.
- **Contact-centre metrics:**
  - service level for up to three SLA thresholds
  - abandon and answer rates, callback requests
  - average speed of answer, wait and talk times
  - a breakdown by day or any interval, and per-agent workload and occupancy
- **Follow-up questions keep their context.** Each chat stores its metrics, and
  conversation memory stays small: recent messages, relevant older ones, and a
  rolling summary.
- **Realistic demo data out of the box.** A queue simulation generates six weeks
  of synthetic data with patterns worth finding.
- **One command to run** with Docker Compose: Postgres, API and web GUI.
- **A clean chat UI:** dark theme, saved chats as tabs, works on phones.
- **Hardened GUI:** CSRF protection on every POST, strict session cookies and
  clear error messages.
- **35 automated tests** that need no database or API key.

## Why it's built this way

### The model reports numbers; it doesn't calculate them

The first version pasted raw CSV rows into the prompt, and only the first 10
per table. Answers about a month of data were really about 10 records, and the
model was doing the arithmetic.

Now `controllers/metrics.py` computes everything with pandas and sends the
model a compact JSON object:
- **totals** for incoming and outgoing contacts
- **a per-interval table**
- **per-agent stats** from both data sources
- **plain-language definitions** of each metric
- **a coverage section** saying how many records are behind it

This makes three things true:

- **Numbers are exact.** The model quotes figures instead of estimating them.
- **The prompt grows only slowly with the data.** Six weeks of Support data,
  about 5,100 records, becomes roughly 10K characters of metrics. Only the
  interval table grows with the date range, and it's capped at 100 rows.
- **The model can explain its numbers.** The definitions tell it how each one
  is calculated, so it can say what a figure means.

### Demo data from a simulation, not random noise

Random numbers make an assistant look dumb: there's nothing to find.
`scripts/generate_data.py` simulates a real queue:

- contacts arrive by time of day and weekday
- each one waits for the next free agent, who also takes lunch and spends time
  on wrap-up
- callers hang up when their patience runs out

So service level, abandons and occupancy move together the way they do in
real life, and there are built-in stories to find: busy Mondays, an
understaffed team and an incident day.

### Small, relevant conversation context

Each request sends the model three things:
- **the chat's stored metrics**
- **some earlier messages:** always the last few, so "why?" works, plus older
  ones that share keywords with the question
- **a rolling summary**, which a cheaper model (`gpt-4o-mini`) updates every 20
  messages

Long conversations stay cheap and focused.

## Does the model get the numbers right?

Here's a spot check of the answer in the screenshot above, comparing what the
model wrote with what `metrics.py` computed:

| | Model's answer | Computed |
|---|---|---|
| Offered contacts | 4,539 | 4,539 |
| Service level within 20 s / 60 s / 120 s | 70.4% / 73.1% / 75.7% | 70.4% / 73.1% / 75.7% |
| Average speed of answer | 13.4 s | 13.4 s |
| Abandon rate | 15.8% | 15.8% |
| Worst day | 31/03/2025 | 31/03/2025 (lowest service level) |
| Worst day: offered / answered / abandoned | 326 / 197 / 101 | 326 / 197 / 101 |

The follow-up ("What would you change first to fix it?") also cited correct
figures: 39.9% service level at 30 s on the worst day, 4 agents at about 50%
occupancy, and weekends as the other weak days.

This is a single manual check, not a systematic evaluation; see
[limitations](#limitations-and-next-steps).

<p>
  <img src="docs/screenshots/follow-up.png" alt="A follow-up answer recommending what to fix first" width="68%">
  <img src="docs/screenshots/mobile.png" alt="The chat on a phone" width="28%">
</p>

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

1. **`/analyze`** validates the filters. `controllers/metrics.py` then builds the
   KPIs, the interval breakdown, per-agent stats, definitions and coverage, and
   stores them on the chat.
2. **`context_builder`** assembles the prompt from the analyst instructions,
   the metrics, the relevant history and the summary. It sends the prompt to
   `gpt-4.1` through the OpenAI Responses API.
3. **`/chat`** answers follow-ups with the same stored metrics.
4. **The GUI** renders the model's Markdown, smoothing over the quirks LLM
   Markdown usually has, and lists saved chats from the database as tabs.

## Quick start (Docker)

```bash
echo "OPENAI_API_KEY=sk-..." > .env
echo "GUI_SECRET_KEY=$(python3 -c 'import secrets; print(secrets.token_hex(32))')" >> .env
docker compose up --build
```

Open <http://localhost:5001>. The API is only reachable from inside the compose
network.

On first start the API container creates the database tables. If
`datatables/` has no CSVs, it also generates the demo data, so you can start
asking questions straight away. Good first questions:

- "How was service level, and which day was the worst?"
- "Which agents carry the most load?"
- "Why are so many callers abandoning?"

## Demo data

`scripts/generate_data.py` creates fully synthetic data: invented agents,
`example.com` emails and fictional 555 phone numbers. It uses only the Python
standard library and gives the same output for the same seed.

```bash
python scripts/generate_data.py                       # six weeks into datatables/
python scripts/generate_data.py --days 90 --seed 7 --force
```

Built-in patterns for the assistant to find:

- **The default range is 03/03/2025–13/04/2025**, across four workgroups:
  Support, Billing, Sales and Onboarding.
- **Mondays are busiest**, and weekends have only one Support agent on shift.
- **Onboarding is understaffed**: it has one agent, a 25% abandon rate and the
  lowest service level.
- **31/03/2025 is an incident day**: Support volume doubles and service level
  drops sharply.

The script won't overwrite existing CSVs unless you pass `--force`.

## Using your own data

Put two CSV exports in `datatables/`. The folder is git-ignored, so real data
never gets committed.

| File | One row per | Columns used |
|---|---|---|
| `Interactions.csv` | queue entry (transfer segment) | `InteractionId`, `OnDate`, `Workgroup`, `UserId`, `InteractionType`, `Direction`, `IsAnswered`, `IsAbandoned`, `IsTransferred`, `IsCallbackRequest`, `TimeInQueue`, `TalkTime`, `InQueueDateTime`, `AnsweredDateTime` |
| `UserStatus.csv` | agent × status × day | `UserId`, `OnDate`, `StatusGroup`, `TotalDuration`, `TotalCount`, `DisplayName` |

- Dates in `OnDate` are `dd/mm/yyyy`, and durations are in seconds.
- Agents are matched across the two files by the part of `UserId` before the
  `@`, so the two systems can use different email domains.
- The placeholder dates some systems write instead of empty values
  (`1753-01-01`, `9999-12-31`) are ignored.
- `tests/fixtures.py` contains a small example of both files.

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

| Optional setting | Purpose |
|---|---|
| `GUI_HTTPS=1` | Set when the GUI is served over HTTPS, directly or behind a proxy. Marks the session cookie Secure. |
| `GUI_DEFAULT_START_DATE`, `GUI_DEFAULT_END_DATE`, `GUI_DEFAULT_WORKGROUP` | The analysis filters. By default the GUI uses the data's full date range and the workgroup with the most incoming contacts. |
| `CCOPT_API_BASE_URL` | Where the GUI finds the API (default `http://localhost:5000`). |
| `FLASK_DEBUG=1` | Debug mode for the API. |
| `SQL_ECHO=1` | Log every SQL statement. |

## Security

- **CSRF:** every POST to the GUI must carry a CSRF token. That includes chat
  follow-ups and the JavaScript call that deletes a chat. The session cookie
  is `SameSite=Lax` and HttpOnly as a second line of defence. A rejected
  request is never echoed back into the input, since it may come from another
  site.
- **`GUI_SECRET_KEY` is required.** It signs the session and tokens, and must
  be the same for every gunicorn worker.
- **HTTPS:** put a reverse proxy such as Caddy or nginx in front of the GUI
  and set `GUI_HTTPS=1`.
- **The REST API has no authentication.** Docker Compose keeps it internal, and
  only the GUI is published.
- **Chats are shared.** There are no user accounts, so everyone who can open
  the GUI sees, and can delete, every chat.

## API

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/analyze` | Compute KPIs for a workgroup and date range, then answer a question. Starts or continues a thread. |
| `POST` | `/chat` | Follow-up question in an existing thread. |
| `GET` | `/threads` | Recent threads, most recently active first, titled by their first question (`?limit=`, max 100). |
| `GET` | `/threads/<id>/messages` | Thread history. |
| `DELETE` | `/threads/<id>` | Delete a thread. |
| `GET` | `/health` | Liveness, and whether an API key is configured. |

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

Errors come back as `{"ok": false, "error": "..."}`:
- **400** for invalid input. An unknown workgroup lists the workgroups that do
  have data in the range.
- **404** for an unknown thread.

## Tests

```bash
python -m unittest discover -s tests -t .
```

There are 35 tests, using synthetic CSVs with hand-checked expected values.
They cover:
- **the KPI calculations**
- **API validation and errors**
- **context selection** for the model
- **the demo data generator**
- **CSRF on every POST path**
- **Markdown rendering** of typical model output

The database and OpenAI are mocked, so no services or API keys are needed.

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
tests/                 Unit tests
docs/screenshots/      README images
Dockerfile, docker-compose.yml
```

## Limitations and next steps

- **Filters aren't in the UI yet.** The GUI analyses one workgroup and date
  range, taken from the data or from environment variables. The API already
  accepts any filters.
- **No user accounts.** Chats are shared by everyone who can open the GUI.
- **Accuracy is spot-checked, not measured.** The next step is a small
  evaluation set: questions with known answers, checked automatically against
  `metrics.py`.
- **Retrieval is keyword-based.** That's fine for analytics chats; embeddings
  would help with long, wide-ranging conversations.
- **Answers aren't streamed**, so longer answers take a few seconds to appear.
- **A natural next step is tool calling**, so the model can request other
  workgroups, dates or intervals itself instead of working from one fixed set
  of metrics.

## Tech

Python · Flask · pandas · SQLAlchemy · PostgreSQL · OpenAI Responses API ·
Docker Compose · gunicorn
