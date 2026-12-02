"""Small synthetic CSVs (no real data) with known, hand-checked KPIs."""
import csv
import tempfile
from pathlib import Path

SENTINEL_HIGH = "9999-12-31 23:59:59.997"
SENTINEL_LOW = "1753-01-01 00:00:00.000"

INTERACTION_COLUMNS = [
    "InteractionId", "OnDate", "Workgroup", "UserId", "InteractionType", "Direction",
    "IsTransferred", "IsAnswered", "IsAbandoned", "TimeInQueue", "TalkTime",
    "InQueueDateTime", "AnsweredDateTime", "IsCallbackRequest",
]
INTERACTIONS = [
    # In range, Support workgroup, 4 incoming + 1 outgoing
    ["I1", "05/06/2025", "Support", "anna@phone.com", "Call", "Incoming", 0, 1, 0, 10, 100,
     "2025-06-05 09:00:00.000", "2025-06-05 09:00:10.000", 0],
    ["I2", "05/06/2025", "Support", "anna@phone.com", "Call", "Incoming", 0, 1, 0, 50, 200,
     "2025-06-05 10:00:00.000", "2025-06-05 10:00:50.000", 0],
    ["I3", "05/06/2025", "Support", "", "Call", "Incoming", 0, 0, 1, 80, 0,
     "2025-06-05 11:00:00.000", SENTINEL_LOW, 0],
    ["I4", "05/06/2025", "Support", "", "Callback", "Incoming", 0, 0, 0, 40, 0,
     "2025-06-05 12:00:00.000", SENTINEL_LOW, 1],
    ["I5", "06/06/2025", "Support", "bob@phone.com", "Call", "Outgoing", 0, 1, 0, 0, 60,
     SENTINEL_HIGH, "2025-06-06 10:00:00.000", 0],
    # Other workgroup in range, and Support out of range: both must be ignored
    ["I6", "05/06/2025", "Sales", "carl@phone.com", "Call", "Incoming", 0, 1, 0, 5, 30,
     "2025-06-05 09:00:00.000", "2025-06-05 09:00:05.000", 0],
    ["I7", "01/01/2025", "Support", "anna@phone.com", "Call", "Incoming", 0, 1, 0, 5, 30,
     "2025-01-01 09:00:00.000", "2025-01-01 09:00:05.000", 0],
]

STATUS_COLUMNS = ["UserId", "OnDate", "StatusGroup", "TotalDuration", "TotalCount", "DisplayName"]
STATUSES = [
    # Different email domain from Interactions on purpose
    ["Anna@corp.com", "05/06/2025", "ONPHONE", 300, 3, "Anna A"],
    ["Anna@corp.com", "05/06/2025", "AVAILABLE", 100, 2, "Anna A"],
    ["Anna@corp.com", "05/06/2025", "SIGNOFF", 5000, 1, "Anna@corp.com"],
    ["Anna@corp.com", "05/06/2025", "MISSEDCALL", 2, 2, "Anna A"],
    ["carl@corp.com", "05/06/2025", "ONPHONE", 50, 1, "Carl C"],  # Sales only
]


def write_fixture_csvs() -> tempfile.TemporaryDirectory:
    tmp = tempfile.TemporaryDirectory()
    for name, columns, rows in [
        ("Interactions.csv", INTERACTION_COLUMNS, INTERACTIONS),
        ("UserStatus.csv", STATUS_COLUMNS, STATUSES),
    ]:
        with open(Path(tmp.name) / name, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(columns)
            writer.writerows(rows)
    return tmp
