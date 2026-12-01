"""Financial identities and SQL boundary checks. Fixtures are for tests only."""
import json
import sqlite3
import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from finance import expected_npv, stress_probability, value_contract


class FinanceTests(unittest.TestCase):
    def setUp(self):
        conf = json.loads((ROOT / "scenarios.json").read_text())
        self.c, self.s = conf["contract"], conf["base"]
        self.w = np.full(24, 1/24)

    def test_performing_cashflows_and_endpoints(self):
        good, bad, paths = value_contract(self.c, self.s, self.w)
        price = self.c["asset_rub"]
        advances_net_of_cost = price * (self.c["advance_share"] - 1 - self.c["origination_share"])
        discount = (1 + self.s["funding_effective_annual"]) ** (paths.month/12)
        direct = advances_net_of_cost + ((paths.scheduled_receipt_rub-paths.service_rub)/discount).sum()
        self.assertAlmostEqual(expected_npv(0, good, bad), direct, places=6)
        self.assertAlmostEqual(expected_npv(1, good, bad), paths.event_path_npv_rub.mean())
        self.assertAlmostEqual(expected_npv(good/(good-bad), good, bad), 0)

    def test_first_month_event_no_double_count(self):
        w = np.zeros(24)
        w[0] = 1
        _, bad, paths = value_contract(self.c, self.s, w)
        first = paths.iloc[0]
        price = self.c["asset_rub"]
        disc = (1+self.s["funding_effective_annual"]) ** (1/12)
        expected = price*(self.c["advance_share"]-1-self.c["origination_share"])
        expected += first.net_recovery_rub/disc**first.sale_month - first.service_rub/disc
        self.assertAlmostEqual(bad, expected)

    def test_stresses(self):
        good, bad, _ = value_contract(self.c, self.s, self.w)
        g, b, _ = value_contract(self.c, {**self.s,"liquidation_haircut":.55}, self.w)
        self.assertEqual(g, good)
        self.assertLess(b, bad)
        _, earlier, paths = value_contract(self.c, {**self.s,"event_lead_months":6}, self.w)
        self.assertLess(earlier, bad)
        self.assertAlmostEqual(paths.event_weight.sum(), 1)
        self.assertTrue(np.allclose(stress_probability(np.array([0, .5, 1]), 2), [0, 2/3, 1]))


class OutcomeTests(unittest.TestCase):
    def test_event_month_cutoff_and_censoring(self):
        # Minimal artificial boundary cases; never used for training or reporting.
        base = dict(ApprovalDate="2018-01-19", FirstDisbursementDate="2018-01-20",
                    GrossApproval=1000, NaicsCode="230000", BusinessType="CORPORATION",
                    LoanStatus="CHGOFF", ProcessingMethod="7a General")
        rows = [dict(base,source_row=i,ChargeOffDate=d) for i,d in enumerate(
                ["2018-01-20", "2019-12-31","2020-01-01",None,"2018-01-19"])]
        rows.append(dict(base,source_row=5,FirstDisbursementDate="2026-03-01",
                         ChargeOffDate=None,LoanStatus="EXEMPT"))
        rows.append(dict(base,source_row=6,ChargeOffDate=None,LoanStatus="EXEMPT"))
        with sqlite3.connect(":memory:") as db:
            pd.DataFrame(rows).to_sql("raw",db,index=False)
            db.executescript((ROOT/"sql/01_cohorts.sql").read_text())
            result = db.execute("SELECT source_row,event_month,bad24 FROM cohort ORDER BY source_row").fetchall()
        self.assertEqual(result,[(0,1,1),(1,24,1),(2,None,0),(6,None,0)])


if __name__ == "__main__":
    unittest.main()
