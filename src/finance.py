"""Contract cash flows, conditional on survival or a single event month."""
import numpy as np
import pandas as pd


def value_contract(contract, scenario, timing):
    n = contract["months"]
    weights = np.asarray(timing, dtype=float)
    if len(weights) != n or (weights < 0).any() or not np.isclose(weights.sum(), 1):
        raise ValueError("Conditional event-month weights must sum to 1.")
    lead = scenario.get("event_lead_months", 0)
    if lead:
        # A collection lag can separate payment cessation from recorded charge-off.
        shifted = np.zeros(n)
        np.add.at(shifted, np.maximum(0, np.arange(n) - lead), weights)
        weights = shifted
    price = contract["asset_rub"]
    initial_balance = price * (1 - contract["advance_share"])
    buyout = price * contract["buyout_share"]
    service = price * contract["monthly_service_share"]
    upfront = -initial_balance - price * contract["origination_share"]
    monthly_rate = contract["tariff_nominal_annual"] / 12
    annuity = sum((1 + monthly_rate) ** -m for m in range(1, n + 1))
    payment = (initial_balance - buyout * (1 + monthly_rate) ** -n) / annuity
    discount = (1 + scenario["funding_effective_annual"]) ** (1 / 12)
    balance = initial_balance
    pv_before = upfront
    rows = []
    for m in range(1, n + 1):
        ead = balance * (1 + monthly_rate)
        sale_month = m + contract["recovery_lag_months"]
        sale_price = (price * (1 - contract["annual_depreciation"]) ** (sale_month / 12)
                      * (1 - scenario["liquidation_haircut"]))
        # Excess sale proceeds go back to borrower. Collection costs fall on lessor.
        net_recovery = min(ead, sale_price) - price * contract["repossession_cost_share"]
        bad_npv = pv_before - service / discount ** m + net_recovery / discount ** sale_month
        balance = ead - payment
        scheduled = payment + (buyout if m == n else 0)
        pv_before += (scheduled - service) / discount ** m
        rows.append((m, weights[m-1], payment, scheduled, service, ead, balance,
                     sale_month, net_recovery, bad_npv))
    if not np.isclose(balance, buyout):
        raise ArithmeticError("Residual principal must equal buyout.")
    paths = pd.DataFrame(rows, columns=["month", "event_weight", "rent_rub",
                         "scheduled_receipt_rub", "service_rub", "ead_rub", "balance_before_buyout_rub",
                         "sale_month", "net_recovery_rub", "event_path_npv_rub"])
    return pv_before, float(weights @ paths.event_path_npv_rub), paths


def stress_probability(p, odds_multiplier):
    if odds_multiplier <= 0:
        raise ValueError("Odds multiplier must be positive.")
    return p * odds_multiplier / (1 - p + p * odds_multiplier)


def expected_npv(p, good, bad):
    return (1 - p) * good + p * bad
