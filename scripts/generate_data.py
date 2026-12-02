#!/usr/bin/env python3
"""
Generate realistic, fully synthetic contact-centre data.

Writes Interactions.csv and UserStatus.csv in the same format the app reads.
Nothing here comes from real people: names are invented, emails use
example.com and phone numbers use the fictional 555 range.

The numbers come from a small queue simulation rather than random noise:
contacts arrive by time-of-day, wait for the next free agent (agents take
lunch breaks and spend time talking and wrapping up), and hang up if the wait
exceeds their patience. So service level, abandons and occupancy all move
together the way they do in a real contact centre. There is one built-in
"incident" day where Support volume spikes, to give the assistant something
to find.

Standard library only. Deterministic for a given --seed.

    python scripts/generate_data.py                  # into datatables/
    python scripts/generate_data.py --days 90 --out /tmp/data --force
"""
import argparse
import csv
import random
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

DEFAULT_OUT = Path(__file__).resolve().parent.parent / "datatables"
DEFAULT_START = date(2025, 3, 3)  # a Monday
SERVER_ID = "DEMO"
TIME_ZONE = "+00:00"
NEVER_ANSWERED = "1753-01-01 00:00:00.000"  # the source system's NULL markers
NOT_QUEUED = "9999-12-31 23:59:59.997"

SHIFT_START = time(8, 0)
SHIFT_END = time(17, 0)

# Per workgroup: weekday incoming volume, average talk seconds, average caller
# patience in seconds, share of chats, and how many agents work it.
WORKGROUPS = {
    "Support": {"volume": 130, "talk": 420, "patience": 160, "chat": 0.15, "agents": 4},
    "Billing": {"volume": 45, "talk": 360, "patience": 120, "chat": 0.0, "agents": 2},
    "Sales": {"volume": 35, "talk": 540, "patience": 90, "chat": 0.10, "agents": 2},
    "Onboarding": {"volume": 25, "talk": 600, "patience": 200, "chat": 0.0, "agents": 1},
}
WEEKEND_AGENTS = {"Support": 1}  # everyone else is off at weekends
HOURLY_WEIGHTS = {  # arrivals by hour of day
    7: 2, 8: 6, 9: 10, 10: 12, 11: 11, 12: 9, 13: 9,
    14: 10, 15: 9, 16: 7, 17: 4, 18: 2, 19: 1,
}
WEEKDAY_FACTOR = [1.2, 1.05, 1.0, 1.0, 0.9, 0.3, 0.2]  # Mon..Sun

FIRST_NAMES = [
    "Ava", "Ben", "Chloe", "Daniel", "Elena", "Felix", "Grace", "Hugo", "Isla",
    "Jonas", "Kara", "Leo", "Maya", "Nico", "Olivia", "Paul", "Rosa", "Sam",
]
LAST_NAMES = [
    "Archer", "Brooks", "Carter", "Dalton", "Ellis", "Foster", "Grant", "Hayes",
    "Irving", "Jensen", "Keller", "Lowe", "Marsh", "Novak", "Owens", "Price",
]

INTERACTION_COLUMNS = [
    "InteractionId", "Segment", "OnDate", "ServerId", "Workgroup", "UserId",
    "ClassificationCode", "InteractionType", "CallType", "Direction",
    "CustomCallData", "IsTransferred", "IsAnswered", "IsInQueue", "IsTalk",
    "IsAbandoned", "TimeInQueue", "TalkTime", "InQueueDateTime",
    "AnsweredDateTime", "UpdateTime", "LastUserId", "LastWorkgroup",
    "IsMessaging", "RemoteAddress", "IsCallbackRequest", "TimeZone",
]
STATUS_COLUMNS = [
    "UserId", "StatusId", "ServerId", "OnDate", "StatusName", "StatusGroup",
    "TotalDuration", "MaxDuraction", "TotalCount", "UpdateTime", "DisplayName",
    "TimeZone",
]


def fmt_ts(dt: datetime) -> str:
    return f"{dt:%Y-%m-%d %H:%M:%S}.{dt.microsecond // 1000:03d}"


def fmt_day(d: date) -> str:
    return f"{d:%d/%m/%Y}"


class Agent:
    def __init__(self, name: str, workgroup: str):
        self.name = name
        self.email = name.lower().replace(" ", ".") + "@example.com"
        self.workgroup = workgroup
        self.free_at = None
        self.lunch = None
        self.stats = None

    def start_day(self, day: date, rng: random.Random):
        start = datetime.combine(day, SHIFT_START)
        self.free_at = start
        lunch_start = datetime.combine(day, time(12, 0)) + timedelta(minutes=rng.randint(0, 90))
        self.lunch = (lunch_start, lunch_start + timedelta(minutes=rng.randint(45, 65)))
        self.stats = {"incoming": [], "outgoing": [], "wrap": [], "missed": 0}

    def next_start(self, after: datetime) -> datetime:
        """Earliest moment this agent can take a new contact."""
        t = max(after, self.free_at)
        if self.lunch[0] <= t < self.lunch[1]:
            t = self.lunch[1]
        return t

    def shift_end(self, day: date) -> datetime:
        return datetime.combine(day, SHIFT_END)


class Generator:
    def __init__(self, start: date, days: int, seed: int):
        self.rng = random.Random(seed)
        self.start = start
        self.days = days
        self.interactions = []
        self.statuses = []
        names = [f"{f} {l}" for f, l in zip(FIRST_NAMES, LAST_NAMES)]
        self.rng.shuffle(names)
        self.agents = {}
        for wg, cfg in WORKGROUPS.items():
            self.agents[wg] = [Agent(names.pop(), wg) for _ in range(cfg["agents"])]
        # Mid-range weekday with a Support volume spike.
        self.incident_day = start + timedelta(days=(days * 2) // 3)
        while self.incident_day.weekday() >= 5:
            self.incident_day += timedelta(days=1)

    # ------------------------------------------------------------------ helpers
    def _id(self) -> str:
        return f"WT{self.rng.getrandbits(128):032x}"

    def _phone(self) -> str:
        return f"+1555{self.rng.randint(0, 9999999):07d}"

    def _talk(self, mean: int) -> int:
        return max(15, int(self.rng.lognormvariate(0, 0.55) * mean * 0.86))

    def _row(self, **values) -> dict:
        row = {c: "" for c in INTERACTION_COLUMNS}
        row.update({
            "ServerId": SERVER_ID, "Segment": 1, "IsTransferred": 0, "IsAnswered": 0,
            "IsInQueue": 0, "IsTalk": 0, "IsAbandoned": 0, "IsMessaging": 0,
            "IsCallbackRequest": 0, "TimeZone": TIME_ZONE, "CallType": "External",
        })
        row.update(values)
        return row

    def _arrivals(self, day: date, wg: str) -> list[datetime]:
        cfg = WORKGROUPS[wg]
        volume = cfg["volume"] * WEEKDAY_FACTOR[day.weekday()] * self.rng.uniform(0.85, 1.15)
        if wg == "Support" and day == self.incident_day:
            volume *= 1.9
        hours = list(HOURLY_WEIGHTS)
        weights = list(HOURLY_WEIGHTS.values())
        times = []
        for _ in range(int(round(volume))):
            hour = self.rng.choices(hours, weights)[0]
            times.append(datetime.combine(day, time(hour)) + timedelta(seconds=self.rng.randint(0, 3599)))
        return sorted(times)

    # --------------------------------------------------------------- simulation
    def _working(self, day: date, wg: str) -> list[Agent]:
        agents = self.agents[wg]
        if day.weekday() >= 5:
            agents = agents[:WEEKEND_AGENTS.get(wg, 0)]
        for a in agents:
            a.start_day(day, self.rng)
        return agents

    def _simulate_queue(self, day: date, wg: str, agents: list[Agent]):
        cfg = WORKGROUPS[wg]
        for arrival in self._arrivals(day, wg):
            is_chat = self.rng.random() < cfg["chat"]
            kind = "Chat" if is_chat else self.rng.choice(["Call"] * 3 + ["Callback"])
            patience = self.rng.expovariate(1 / cfg["patience"]) * (3 if is_chat else 1)
            base = self._row(
                InteractionId=self._id(), OnDate=fmt_day(day), Workgroup=wg,
                InteractionType=kind, Direction="Incoming",
                IsMessaging=int(is_chat), InQueueDateTime=fmt_ts(arrival),
                RemoteAddress="" if is_chat else self._phone(),
            )
            candidates = [(a.next_start(arrival), a) for a in agents
                          if a.next_start(arrival) < a.shift_end(day)]
            if candidates:
                # Earliest available; ties go to the agent idle the longest.
                start, agent = min(candidates, key=lambda c: (c[0], c[1].free_at))
                wait = (start - arrival).total_seconds()
            else:
                agent, wait = None, None

            if agent is not None and wait <= patience:
                self._answer(base, agent, arrival, start, cfg["talk"])
            else:
                waited = int(min(patience, wait) if wait is not None else self.rng.uniform(20, 90))
                gave_up = arrival + timedelta(seconds=waited)
                callback = (wait is None or waited > 45) and not is_chat and self.rng.random() < 0.4
                base.update(
                    IsAbandoned=0 if callback else 1, IsCallbackRequest=int(callback),
                    TimeInQueue=waited, TalkTime=0, AnsweredDateTime=NEVER_ANSWERED,
                    UpdateTime=fmt_ts(gave_up),
                )
                self.interactions.append(base)
                if agents and self.rng.random() < 0.08:
                    self.rng.choice(agents).stats["missed"] += 1
                if callback:
                    self._callback(base, day, agents)

    def _answer(self, row: dict, agent: Agent, arrival: datetime, start: datetime, talk_mean: int):
        talk = self._talk(talk_mean)
        wrap = self.rng.randint(20, 90)
        end = start + timedelta(seconds=talk)
        agent.free_at = end + timedelta(seconds=wrap)
        agent.stats["incoming"].append(talk)
        agent.stats["wrap"].append(wrap)
        row.update(
            UserId=agent.email, IsAnswered=1, TimeInQueue=int((start - arrival).total_seconds()),
            TalkTime=talk, AnsweredDateTime=fmt_ts(start), UpdateTime=fmt_ts(end),
        )
        self.interactions.append(row)
        if self.rng.random() < 0.04:
            self._transfer(row, agent, end)

    def _transfer(self, row: dict, from_agent: Agent, at: datetime):
        target_wg = self.rng.choice([w for w in WORKGROUPS if w != from_agent.workgroup])
        target = self.rng.choice(self.agents[target_wg])
        wait = self.rng.randint(5, 120)
        talk = self._talk(WORKGROUPS[target_wg]["talk"])
        answered = at + timedelta(seconds=wait)
        self.interactions.append(self._row(
            InteractionId=row["InteractionId"], Segment=2, OnDate=row["OnDate"],
            Workgroup=target_wg, UserId=target.email, InteractionType=row["InteractionType"],
            Direction="Incoming", IsTransferred=1, IsAnswered=1, TimeInQueue=wait,
            TalkTime=talk, InQueueDateTime=fmt_ts(at), AnsweredDateTime=fmt_ts(answered),
            UpdateTime=fmt_ts(answered + timedelta(seconds=talk)),
            LastUserId=from_agent.email, LastWorkgroup=from_agent.workgroup,
            RemoteAddress=row["RemoteAddress"],
        ))

    def _callback(self, request_row: dict, day: date, agents: list[Agent]):
        if not agents:
            return  # nobody on shift; the request stays open
        agent = self.rng.choice(agents)
        at = datetime.combine(day, time(self.rng.randint(13, 16))) + timedelta(minutes=self.rng.randint(0, 59))
        connected = self.rng.random() < 0.8
        talk = self._talk(WORKGROUPS[agent.workgroup]["talk"]) if connected else 0
        if connected:
            agent.stats["outgoing"].append(talk)
        self.interactions.append(self._row(
            InteractionId=self._id(), OnDate=fmt_day(day), Workgroup=agent.workgroup,
            UserId=agent.email, InteractionType="Callback", Direction="Outgoing",
            IsAnswered=int(connected), IsAbandoned=int(not connected), TimeInQueue=0,
            TalkTime=talk, InQueueDateTime=NOT_QUEUED,
            AnsweredDateTime=fmt_ts(at) if connected else NEVER_ANSWERED,
            UpdateTime=fmt_ts(at + timedelta(seconds=talk + 20)),
            RemoteAddress=request_row["RemoteAddress"],
        ))

    def _outbound(self, day: date, agents: list[Agent]):
        for agent in agents:
            for _ in range(self.rng.randint(1, 5)):
                at = datetime.combine(day, time(self.rng.randint(9, 16))) + timedelta(minutes=self.rng.randint(0, 59))
                connected = self.rng.random() < 0.75
                talk = self._talk(240) if connected else 0
                if connected:
                    agent.stats["outgoing"].append(talk)
                self.interactions.append(self._row(
                    InteractionId=self._id(), OnDate=fmt_day(day), Workgroup=agent.workgroup,
                    UserId=agent.email, InteractionType="Call", Direction="Outgoing",
                    IsAnswered=int(connected), IsAbandoned=int(not connected),
                    TimeInQueue=0, TalkTime=talk, InQueueDateTime=NOT_QUEUED,
                    AnsweredDateTime=fmt_ts(at) if connected else NEVER_ANSWERED,
                    UpdateTime=fmt_ts(at + timedelta(seconds=talk + 15)),
                    RemoteAddress=self._phone(),
                ))

    def _agent_statuses(self, day: date, agent: Agent):
        s = agent.stats
        shift = (agent.shift_end(day) - datetime.combine(day, SHIFT_START)).total_seconds()
        lunch = int((agent.lunch[1] - agent.lunch[0]).total_seconds())
        breaks = lunch + self.rng.randint(0, 900)
        paperwork = self.rng.randint(600, 2400)
        unavailable = self.rng.choice([0, 0, 0, self.rng.randint(300, 1800)])
        missed = [self.rng.randint(15, 30) for _ in range(s["missed"])]
        busy = sum(s["incoming"]) + sum(s["outgoing"]) + sum(s["wrap"]) + sum(missed)
        # Busy days run over: on-phone time can push past the planned shift.
        available = max(0, int(shift - busy - breaks - paperwork - unavailable))
        logged_in = available + busy + breaks + paperwork + unavailable
        updated = fmt_ts(datetime.combine(day, SHIFT_START) + timedelta(seconds=logged_in))

        def add(status, group, durations):
            durations = [int(d) for d in durations if d > 0]
            if not durations:
                return
            self.statuses.append({
                "UserId": agent.email, "StatusId": status, "ServerId": SERVER_ID,
                "OnDate": fmt_day(day), "StatusName": status, "StatusGroup": group,
                "TotalDuration": sum(durations), "MaxDuraction": max(durations),
                "TotalCount": len(durations), "UpdateTime": updated,
                "DisplayName": agent.name, "TimeZone": TIME_ZONE,
            })

        add("Available", "AVAILABLE", self._split(available))
        add("Incoming Call", "ONPHONE", s["incoming"])
        add("Outgoing Call", "ONPHONE", s["outgoing"])
        add("Wrap Up", "ONPHONE", s["wrap"])
        add("Break", "BREAK", [lunch, breaks - lunch])
        add("Paperwork", "PAPERWORK", self._split(paperwork))
        add("Unavailable", "UNAVAILABLE", [unavailable])
        add("Missed Call", "MISSEDCALL", missed)
        add("SIGNOFF", "SIGNOFF", [86400 - logged_in])

    def _split(self, total: int) -> list[int]:
        if total <= 0:
            return []
        parts = self.rng.randint(3, 12)
        cuts = sorted(self.rng.sample(range(1, total), min(parts - 1, total - 1))) if total > 1 else []
        edges = [0, *cuts, total]
        return [b - a for a, b in zip(edges, edges[1:])]

    # ---------------------------------------------------------------------- run
    def run(self):
        for offset in range(self.days):
            day = self.start + timedelta(days=offset)
            on_shift = []
            for wg in WORKGROUPS:
                agents = self._working(day, wg)
                self._simulate_queue(day, wg, agents)
                on_shift += agents
            self._outbound(day, [a for a in on_shift if day.weekday() < 5])
            for agent in on_shift:
                self._agent_statuses(day, agent)
        self.interactions.sort(key=lambda r: (r["InQueueDateTime"] if r["InQueueDateTime"] != NOT_QUEUED
                                              else r["AnsweredDateTime"], r["Segment"]))


def write_csv(path: Path, columns: list[str], rows: list[dict]):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output folder (default: datatables/)")
    parser.add_argument("--start", type=date.fromisoformat, default=DEFAULT_START,
                        help=f"first day, yyyy-mm-dd (default: {DEFAULT_START})")
    parser.add_argument("--days", type=int, default=42, help="number of days (default: 42)")
    parser.add_argument("--seed", type=int, default=42, help="random seed (default: 42)")
    parser.add_argument("--force", action="store_true", help="overwrite existing CSVs")
    args = parser.parse_args(argv)

    targets = [args.out / "Interactions.csv", args.out / "UserStatus.csv"]
    existing = [p for p in targets if p.exists()]
    if existing and not args.force:
        print(f"Refusing to overwrite {', '.join(map(str, existing))} (use --force).", file=sys.stderr)
        return 1
    if args.days < 1:
        parser.error("--days must be at least 1")

    gen = Generator(args.start, args.days, args.seed)
    gen.run()
    args.out.mkdir(parents=True, exist_ok=True)
    write_csv(targets[0], INTERACTION_COLUMNS, gen.interactions)
    write_csv(targets[1], STATUS_COLUMNS, gen.statuses)
    end = args.start + timedelta(days=args.days - 1)
    print(f"Wrote {len(gen.interactions)} interactions and {len(gen.statuses)} status rows "
          f"for {args.start:%d/%m/%Y}-{end:%d/%m/%Y} to {args.out} "
          f"(Support incident day: {gen.incident_day:%d/%m/%Y}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
