"""Run from any directory. Offline inputs and deterministic outputs."""
import argparse
import gzip
import hashlib
import json
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import brentq
from scipy.special import expit
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, log_loss, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from finance import expected_npv, stress_probability, value_contract

ROOT = Path(__file__).resolve().parents[1]
EXTRACT_HASH = "d5f1911fe0ea6d08c76042e2c14b8dd722c881106658ed33ce738be77ad090b5"
FEATURES = ["log_amount", "sector", "legal_form", "program"]


def load_cohorts(db):
    extract = ROOT / "data/sba_sectors.csv.gz"
    with gzip.open(extract, "rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != EXTRACT_HASH:
            raise ValueError("Input differs from documented SBA extract.")
    raw = pd.read_csv(extract, dtype={"NaicsCode": str})
    raw.to_sql("raw", db, index=False)
    db.executescript((ROOT / "sql/01_cohorts.sql").read_text())
    loans = pd.read_sql("SELECT * FROM cohort ORDER BY source_row", db)
    loans["log_amount"] = np.log(loans.amount_usd)
    return raw, loans


def fit(train, cal):
    preprocess = ColumnTransformer([
        ("numeric", StandardScaler(), ["log_amount"]),
        ("category", OneHotEncoder(handle_unknown="ignore"), FEATURES[1:])])
    model = make_pipeline(preprocess, LogisticRegression(C=1, max_iter=1000, tol=1e-8))
    model.fit(train[FEATURES], train.bad24)
    logits = model.decision_function(cal[FEATURES])
    # Intercept-only recalibration preserves ranking; rare events make a new slope unstable.
    offset = brentq(lambda b: expit(logits + b).mean() - cal.bad24.mean(), -30, 30)
    edges = np.quantile(expit(logits + offset), [0.2, 0.4, 0.6, 0.8])
    return model, offset, edges


def score_metrics(y, p):
    auc = roc_auc_score(y, p)
    return dict(roc_auc=auc, gini=2*auc-1, average_precision=average_precision_score(y, p),
                brier=brier_score_loss(y, p), log_loss=log_loss(y, p),
                mean_prediction=np.mean(p), observed_rate=np.mean(y))


def bootstrap_auc(frame, p):
    # Cluster by vintage month. Conditional on the fixed model and these vintages.
    rng = np.random.default_rng(42)
    groups = list(frame.groupby("vintage", sort=True).indices.values())
    y = frame.bad24.to_numpy()
    values = []
    for _ in range(1000):
        idx = np.concatenate([groups[i] for i in rng.integers(len(groups), size=len(groups))])
        if np.unique(y[idx]).size == 2:
            values.append(roc_auc_score(y[idx], p[idx]))
    return np.quantile(values, [0.025, 0.975]).tolist()


def write_table(frame, dest):
    frame.to_csv(dest, index=False, float_format="%.10g")


def price_grid(contract, scenario, weights):
    rows = []
    # Exogenous grid of final 24-month scenario probabilities.
    for pd24 in [0, 0.01, 0.05, 0.10, 0.20]:
        def npv_at(tariff):
            good, bad, _ = value_contract({**contract, "tariff_nominal_annual": tariff},
                                           scenario, weights)
            return expected_npv(pd24, good, bad)
        if npv_at(0) >= 0:
            floor = 0.0
        elif npv_at(1) < 0:
            floor = np.nan  # Outside the search interval [0%, 100%].
        else:
            floor = brentq(npv_at, 0, 1)
        rows.append(dict(pd24_scenario=pd24, min_nominal_tariff=floor,
                         npv_at_configured_tariff=npv_at(contract["tariff_nominal_annual"])))
    return pd.DataFrame(rows)


def main(out, db_path=None):
    out.mkdir(parents=True, exist_ok=True)
    config = json.loads((ROOT / "scenarios.json").read_text())
    contract, base = config["contract"], config["base"]
    if contract["months"] != 24:
        raise ValueError("Contract horizon must match the 24-month target.")
    db = sqlite3.connect(":memory:")
    raw, loans = load_cohorts(db)
    train, cal, test = [loans.loc[loans.split == k].reset_index(drop=True)
                        for k in ("train", "calibration", "test")]
    for earlier, later in [(train, cal), (cal, test)]:
        last_outcome = pd.Timestamp(earlier.vintage.max()) + pd.DateOffset(months=24)
        if last_outcome > pd.Timestamp(later.vintage.min()):
            raise ValueError("Label observation windows overlap the next evaluation period.")
    model, offset, edges = fit(train, cal)
    logits = model.decision_function(test[FEATURES])
    p = expit(logits + offset)
    scores = pd.DataFrame({"source_row": test.source_row, "pd_proxy": p,
                           "risk_band": np.searchsorted(edges, p, side="left")+1})
    scores.to_sql("scores", db, index=False)
    benchmarks = {
        "constant_train": np.full(len(test), train.bad24.mean()),
        "constant_calibration": np.full(len(test), cal.bad24.mean()),
        "logistic_raw": expit(logits), "logistic_calibrated": p}
    metrics = pd.DataFrame([{"model": k, **score_metrics(test.bad24, v)}
                            for k, v in benchmarks.items()])
    write_table(metrics, out / "metrics.csv")
    weights = train.event_month.value_counts().reindex(range(1,25), fill_value=0)
    weights = weights / weights.sum()
    scenarios = {"base": base, **{k: {**base, **v} for k, v in config["stresses"].items()}}
    assumptions, cashflows, decisions, tariffs = [], [], [], []
    for name, scenario in scenarios.items():
        good, bad, paths = value_contract(contract, scenario, weights)
        stressed_p = stress_probability(p, scenario["pd_odds_multiplier"])
        npv = expected_npv(stressed_p, good, bad)
        # When outside [0,1] there is no interior break-even probability.
        cutoff = good / (good - bad) if good != bad else None
        assumptions.append(dict(scenario=name, no_event_npv_rub=good, event_npv_rub=bad,
                                breakeven_stressed_pd=cutoff))
        cashflows.append(paths.assign(scenario=name))
        tariffs.append(price_grid(contract, scenario, weights).assign(scenario=name))
        decisions.append(pd.DataFrame(dict(scenario=name, source_row=test.source_row,
                                           pd_scenario=stressed_p, npv=npv, approved=(npv>0).astype(int))))
    pd.concat(decisions).to_sql("decisions", db, index=False)
    db.executescript((ROOT / "sql/02_reporting.sql").read_text())
    reports = {}
    for view, order in [("policy_report", "scenario,policy"), ("calibration_report", "risk_band"),
                        ("vintage_report", "year,quarter"), ("segment_report", "sector")]:
        reports[view] = pd.read_sql(f"SELECT * FROM {view} ORDER BY {order}", db)
        write_table(reports[view], out / f"{view}.csv")
    tariff_grid = pd.concat(tariffs)
    write_table(tariff_grid, out / "tariff_floor.csv")
    write_table(pd.concat(cashflows), out / "cashflows.csv")
    write_table(pd.DataFrame(assumptions), out / "break_even.csv")
    splits = loans.groupby("split").agg(loans=("source_row","size"), events=("bad24","sum"),
                         first_month=("vintage","min"), last_month=("vintage","max")).reset_index()
    write_table(splits, out / "splits.csv")
    audit = dict(input_rows=len(raw), missing_disbursement=int(raw.FirstDisbursementDate.isna().sum()),
                 eligible_rows=len(loans), logit_calibration_offset=offset,
                 calibration_quintile_edges=edges.tolist(), test_auc_95pct_month_bootstrap=bootstrap_auc(test,p))
    (out / "audit.json").write_text(json.dumps(audit, indent=2)+"\n")
    from plot_report import plot
    plot(reports["calibration_report"], tariff_grid, contract["tariff_nominal_annual"], out / "overview.png")
    if db_path is not None:
        # Refuse to overwrite an existing user database.
        with db_path.open("xb"):
            pass
        with sqlite3.connect(db_path) as saved_db:
            db.backup(saved_db)
    db.close()
    print(metrics.to_string(index=False))
    print("Reports:", out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "results")
    parser.add_argument("--db", type=Path, help="Save a new SQLite file for interactive analysis")
    args = parser.parse_args()
    main(args.out, args.db)
