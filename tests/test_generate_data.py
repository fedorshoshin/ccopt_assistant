import importlib.util
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

from controllers.metrics import build_metrics

_spec = importlib.util.spec_from_file_location(
    "generate_data", Path(__file__).resolve().parent.parent / "scripts" / "generate_data.py"
)
generate_data = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(generate_data)


def _run(*args) -> int:
    with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
        return generate_data.main(list(args))


class GenerateDataTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_output_works_with_the_app_for_every_workgroup(self):
        self.assertEqual(_run("--out", str(self.out), "--days", "14"), 0)
        for wg in generate_data.WORKGROUPS:
            with self.subTest(workgroup=wg):
                m = build_metrics("03/03/2025", "16/03/2025", wg, [20, 60], 60, data_dir=self.out)
                inc = m["interactions"]["incoming"]
                self.assertGreater(inc["offered"], 0)
                self.assertGreater(inc["answered"], 0)
                self.assertEqual(m["coverage"]["agents_with_status_data"],
                                 m["coverage"]["agents_in_interactions"])
                for agent in m["agent_status"]:
                    self.assertTrue(0 <= agent["occupancy_pct"] <= 100)

    def test_same_seed_same_data(self):
        a, b = self.out / "a", self.out / "b"
        _run("--out", str(a), "--days", "3")
        _run("--out", str(b), "--days", "3")
        for name in ["Interactions.csv", "UserStatus.csv"]:
            self.assertEqual((a / name).read_text(), (b / name).read_text())

    def test_status_days_add_up_to_24_hours(self):
        _run("--out", str(self.out), "--days", "3")
        import csv
        totals = {}
        with open(self.out / "UserStatus.csv") as f:
            for row in csv.DictReader(f):
                key = (row["UserId"], row["OnDate"])
                totals[key] = totals.get(key, 0) + int(row["TotalDuration"])
        self.assertTrue(totals)
        self.assertEqual(set(totals.values()), {86400})

    def test_refuses_to_overwrite_without_force(self):
        self.assertEqual(_run("--out", str(self.out), "--days", "1"), 0)
        before = (self.out / "Interactions.csv").read_text()
        self.assertEqual(_run("--out", str(self.out), "--days", "2"), 1)
        self.assertEqual((self.out / "Interactions.csv").read_text(), before)
        self.assertEqual(_run("--out", str(self.out), "--days", "2", "--force"), 0)


if __name__ == "__main__":
    unittest.main()
