import unittest

from controllers.metrics import InputError, build_metrics, parse_date
from tests.fixtures import write_fixture_csvs


class BuildMetricsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = write_fixture_csvs()
        cls.m = build_metrics("05/06/2025", "2025-06-06", "support", [30, "60", ""], None,
                              data_dir=cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_filters_by_date_and_workgroup_case_insensitively(self):
        self.assertEqual(self.m["coverage"]["interaction_records_analysed"], 5)
        self.assertEqual(self.m["filters"]["sla_seconds"], [30, 60])

    def test_incoming_kpis(self):
        inc = self.m["interactions"]["incoming"]
        self.assertEqual(
            (inc["offered"], inc["answered"], inc["abandoned"], inc["callback_requested"]),
            (4, 2, 1, 1),
        )
        self.assertEqual(inc["service_level_pct"], {"30s": 25.0, "60s": 50.0})
        self.assertEqual(inc["asa_s"], 30.0)
        self.assertEqual(inc["abandon_rate_pct"], 25.0)
        self.assertEqual(inc["avg_talk_s"], 150.0)
        self.assertEqual(inc["max_wait_s"], 80)

    def test_outgoing_kpis(self):
        self.assertEqual(self.m["interactions"]["outgoing"],
                         {"total": 1, "connected": 1, "total_talk_s": 60})

    def test_intervals_ignore_sentinel_dates(self):
        starts = [r["interval_start"] for r in self.m["intervals"]["rows"]]
        self.assertEqual(starts, ["2025-06-05 00:00", "2025-06-06 00:00"])

    def test_agents_from_interactions(self):
        anna = self.m["agents"][0]
        self.assertEqual((anna["agent"], anna["handled"], anna["avg_talk_s"]), ("anna", 2, 150.0))

    def test_status_only_for_workgroup_agents_across_email_domains(self):
        status = self.m["agent_status"]
        self.assertEqual([s["agent"] for s in status], ["anna"])  # carl is Sales-only
        anna = status[0]
        self.assertEqual(anna["name"], "Anna A")
        self.assertEqual(anna["logged_in_s"], 402)  # SIGNOFF excluded
        self.assertEqual(anna["occupancy_pct"], 75.0)
        self.assertEqual(anna["missed_calls"], 2)


class InputValidationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = write_fixture_csvs()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_dates_are_day_first(self):
        self.assertEqual(str(parse_date("05/06/2025", "d").date()), "2025-06-05")
        self.assertEqual(str(parse_date("2025-06-05", "d").date()), "2025-06-05")

    def test_rejects_bad_input(self):
        bad = [
            ("31/02/2025", "06/06/2025", "Support", []),
            ("06/06/2025", "05/06/2025", "Support", []),
            ("05/06/2025", "06/06/2025", "", []),
            ("05/06/2025", "06/06/2025", "Support", ["abc"]),
            ("05/06/2025", "06/06/2025", "Support", [-5]),
        ]
        for args in bad:
            with self.subTest(args=args), self.assertRaises(InputError):
                build_metrics(*args, data_dir=self.tmp.name)

    def test_unknown_workgroup_lists_available_ones(self):
        with self.assertRaises(InputError) as ctx:
            build_metrics("05/06/2025", "06/06/2025", "Nope", data_dir=self.tmp.name)
        self.assertIn("Sales, Support", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
