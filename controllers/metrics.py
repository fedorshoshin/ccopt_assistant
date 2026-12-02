"""
Turns the raw CSV tables into compact contact-centre KPIs for the LLM.

The model never sees raw rows. It gets totals computed over *every* row that
matches the filters, so its answers cover the whole date range instead of a
sample, and the prompt stays small no matter how big the tables get.
"""
import re
from pathlib import Path

import pandas as pd

DATA_DIR = Path(__file__).resolve().parent.parent / "datatables"

MAX_INTERVAL_ROWS = 100
MAX_AGENT_ROWS = 25
DEFAULT_INTERVAL_MINUTES = 1440  # one row per day

# The source system writes 1753-01-01 / 9999-12-31 instead of NULL.
_VALID_FROM = pd.Timestamp("1900-01-01")
_VALID_TO = pd.Timestamp("9000-01-01")

DEFINITIONS = {
    "offered": "Incoming queue entries for the workgroup (each transfer segment counts once).",
    "callback_requested": "Incoming contacts that ended with the customer asking to be called back.",
    "service_level_pct": "Share of offered contacts answered within N seconds of queue time.",
    "asa_s": "Average speed of answer: mean queue time of answered incoming contacts.",
    "avg_talk_s": "Mean talk time of answered contacts with talk time above zero.",
    "occupancy_pct": "ONPHONE time / (ONPHONE + AVAILABLE time) from UserStatus.",
    "logged_in_s": "All UserStatus time except SIGNOFF.",
    "times": "Durations are seconds. Timestamps are local to each record's server time zone.",
}


class InputError(ValueError):
    """Bad request parameters; the message is safe to show to the user."""


# ----------------------------
# Input parsing
# ----------------------------
def parse_date(value, field: str) -> pd.Timestamp:
    """Accepts dd/mm/yyyy (what the GUI sends) or yyyy-mm-dd."""
    text = str(value or "").strip()
    fmt = "%d/%m/%Y" if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", text) else "%Y-%m-%d"
    ts = pd.to_datetime(text, format=fmt, errors="coerce")
    if pd.isna(ts):
        raise InputError(f"{field} must be dd/mm/yyyy or yyyy-mm-dd, got {value!r}.")
    return ts


def parse_slas(values) -> list[int]:
    """SLA thresholds in seconds; empty values are skipped."""
    slas = []
    for raw in values:
        if raw is None or str(raw).strip() == "":
            continue
        try:
            seconds = int(float(raw))
        except (TypeError, ValueError):
            raise InputError(f"SLA values must be numbers of seconds, got {raw!r}.")
        if seconds <= 0:
            raise InputError(f"SLA values must be positive, got {raw!r}.")
        slas.append(seconds)
    return sorted(set(slas))


def parse_interval(value) -> int:
    if value is None or str(value).strip() == "":
        return DEFAULT_INTERVAL_MINUTES
    try:
        minutes = int(float(value))
    except (TypeError, ValueError):
        raise InputError(f"interval must be a number of minutes, got {value!r}.")
    if not 1 <= minutes <= 43200:
        raise InputError("interval must be between 1 and 43200 minutes.")
    return minutes


# ----------------------------
# Loading
# ----------------------------
def _read_csv(name: str, data_dir: Path) -> pd.DataFrame:
    path = Path(data_dir) / name
    if not path.exists():
        raise FileNotFoundError(f"CSV not found: {path}")
    df = pd.read_csv(path)
    df["OnDate"] = pd.to_datetime(df["OnDate"], format="%d/%m/%Y", errors="coerce")
    return df


def _clean_timestamp(series: pd.Series) -> pd.Series:
    ts = pd.to_datetime(series, errors="coerce")
    return ts.where((ts > _VALID_FROM) & (ts < _VALID_TO))


def agent_key(series: pd.Series) -> pd.Series:
    """'Jane@corp.com' -> 'jane'. The two tables use different email domains."""
    return series.astype("string").str.split("@").str[0].str.strip().str.lower()


def _in_range(df: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    return df[(df["OnDate"] >= start) & (df["OnDate"] <= end)]


# ----------------------------
# KPIs
# ----------------------------
def _pct(part, whole):
    return round(100.0 * part / whole, 1) if whole else None


def _mean(series: pd.Series):
    return round(float(series.mean()), 1) if len(series) else None


def _queue_kpis(df: pd.DataFrame, slas: list[int]) -> dict:
    """KPIs for incoming queue entries; reused for totals and per interval."""
    incoming = df[df["Direction"] == "Incoming"]
    answered = incoming[incoming["IsAnswered"] == 1]
    abandoned = incoming[(incoming["IsAnswered"] == 0) & (incoming["IsAbandoned"] == 1)]
    callbacks = incoming[
        (incoming["IsAnswered"] == 0)
        & (incoming["IsAbandoned"] == 0)
        & (incoming["IsCallbackRequest"] == 1)
    ]
    offered = len(incoming)
    talk = answered["TalkTime"][answered["TalkTime"] > 0]
    return {
        "offered": offered,
        "answered": len(answered),
        "abandoned": len(abandoned),
        "callback_requested": len(callbacks),
        "answer_rate_pct": _pct(len(answered), offered),
        "abandon_rate_pct": _pct(len(abandoned), offered),
        "service_level_pct": {
            f"{s}s": _pct(int((answered["TimeInQueue"] <= s).sum()), offered) for s in slas
        },
        "asa_s": _mean(answered["TimeInQueue"]),
        "max_wait_s": int(incoming["TimeInQueue"].max()) if offered else None,
        "avg_wait_before_abandon_s": _mean(abandoned["TimeInQueue"]),
        "avg_talk_s": _mean(talk),
    }


def interaction_kpis(df: pd.DataFrame, slas: list[int]) -> dict:
    outgoing = df[df["Direction"] == "Outgoing"]
    by_type = (
        df.assign(InteractionType=df["InteractionType"].fillna("unknown"))
        .groupby(["InteractionType", "Direction"]).size()
    )
    return {
        "total_records": len(df),
        "unique_interactions": int(df["InteractionId"].nunique()),
        "transferred_segments": int((df["IsTransferred"] == 1).sum()),
        "incoming": _queue_kpis(df, slas),
        "outgoing": {
            "total": len(outgoing),
            "connected": int((outgoing["IsAnswered"] == 1).sum()),
            "total_talk_s": int(outgoing["TalkTime"].sum()),
        },
        "by_type": [
            {"type": t, "direction": d, "count": int(n)} for (t, d), n in by_type.items()
        ],
    }


def interval_kpis(df: pd.DataFrame, slas: list[int], minutes: int) -> dict:
    # Queue entry time, else answer time, else the record's date.
    when = (
        _clean_timestamp(df["InQueueDateTime"])
        .fillna(_clean_timestamp(df["AnsweredDateTime"]))
        .fillna(df["OnDate"])
    )
    buckets = when.dt.floor(f"{minutes}min")
    rows = []
    for start, group in df.groupby(buckets):
        q = _queue_kpis(group, slas)
        rows.append({
            "interval_start": start.strftime("%Y-%m-%d %H:%M"),
            "records": len(group),
            "offered": q["offered"],
            "answered": q["answered"],
            "abandoned": q["abandoned"],
            "service_level_pct": q["service_level_pct"],
            "asa_s": q["asa_s"],
        })
    total = len(rows)
    truncated = total > MAX_INTERVAL_ROWS
    if truncated:
        # Keep the busiest intervals, still in time order.
        keep = sorted(rows, key=lambda r: r["records"], reverse=True)[:MAX_INTERVAL_ROWS]
        rows = sorted(keep, key=lambda r: r["interval_start"])
    return {
        "interval_minutes": minutes,
        "total_intervals_with_activity": total,
        "truncated_to_busiest": MAX_INTERVAL_ROWS if truncated else None,
        "rows": rows,
    }


def agent_interaction_kpis(df: pd.DataFrame) -> list[dict]:
    handled = df[(df["IsAnswered"] == 1) & df["UserId"].notna()]
    rows = []
    for agent, group in handled.groupby("UserId"):
        incoming = group[group["Direction"] == "Incoming"]
        talk = group["TalkTime"][group["TalkTime"] > 0]
        rows.append({
            "agent": agent_key(pd.Series([agent])).iloc[0],
            "handled": len(group),
            "handled_incoming": len(incoming),
            "handled_outgoing": len(group) - len(incoming),
            "total_talk_s": int(group["TalkTime"].sum()),
            "avg_talk_s": _mean(talk),
            "asa_s": _mean(incoming["TimeInQueue"]),
        })
    rows.sort(key=lambda r: r["handled"], reverse=True)
    return rows[:MAX_AGENT_ROWS]


def agent_status_kpis(df: pd.DataFrame) -> list[dict]:
    rows = []
    for key, group in df.groupby(agent_key(df["UserId"])):
        by_group = group.groupby("StatusGroup")["TotalDuration"].sum()
        on_phone = int(by_group.get("ONPHONE", 0))
        available = int(by_group.get("AVAILABLE", 0))
        names = group["DisplayName"].dropna()
        names = names[~names.str.contains("@")]
        rows.append({
            "agent": key,
            "name": names.mode().iloc[0] if len(names) else None,
            "days_logged": int(group["OnDate"].nunique()),
            "logged_in_s": int(by_group.drop("SIGNOFF", errors="ignore").sum()),
            "seconds_by_status_group": {k: int(v) for k, v in by_group.items() if k != "SIGNOFF"},
            "occupancy_pct": _pct(on_phone, on_phone + available),
            "missed_calls": int(group.loc[group["StatusGroup"] == "MISSEDCALL", "TotalCount"].sum()),
        })
    rows.sort(key=lambda r: r["logged_in_s"], reverse=True)
    return rows[:MAX_AGENT_ROWS]


# ----------------------------
# Entry point
# ----------------------------
def build_metrics(start_date, end_date, workgroup, slas=(), interval=None,
                  data_dir: Path = DATA_DIR) -> dict:
    """
    Raises InputError for bad parameters or when no interactions match.
    """
    start = parse_date(start_date, "start_date")
    end = parse_date(end_date, "end_date")
    if end < start:
        raise InputError("end_date must be on or after start_date.")
    sla_list = parse_slas(slas)
    minutes = parse_interval(interval)
    workgroup = str(workgroup or "").strip()
    if not workgroup:
        raise InputError("workgroup is required.")

    interactions = _in_range(_read_csv("Interactions.csv", data_dir), start, end)
    wg = interactions[
        interactions["Workgroup"].fillna("").str.strip().str.casefold() == workgroup.casefold()
    ]
    if wg.empty:
        available = sorted(interactions["Workgroup"].dropna().unique())
        hint = ", ".join(available[:15]) if available else "none"
        raise InputError(
            f"No interactions for workgroup '{workgroup}' between "
            f"{start:%d/%m/%Y} and {end:%d/%m/%Y}. Workgroups with data in that range: {hint}."
        )

    # Only the agents who worked this workgroup's contacts in the range.
    agents = set(agent_key(wg["UserId"].dropna()))
    status = _in_range(_read_csv("UserStatus.csv", data_dir), start, end)
    status = status[agent_key(status["UserId"]).isin(agents)]

    return {
        "filters": {
            "start_date": f"{start:%Y-%m-%d}",
            "end_date": f"{end:%Y-%m-%d}",
            "workgroup": workgroup,
            "sla_seconds": sla_list,
            "interval_minutes": minutes,
        },
        "coverage": {
            "interaction_records_analysed": len(wg),
            "agents_in_interactions": len(agents),
            "agents_with_status_data": int(agent_key(status["UserId"]).nunique()),
            "status_records_analysed": len(status),
        },
        "definitions": DEFINITIONS,
        "interactions": interaction_kpis(wg, sla_list),
        "intervals": interval_kpis(wg, sla_list, minutes),
        "agents": agent_interaction_kpis(wg),
        "agent_status": agent_status_kpis(status),
    }
