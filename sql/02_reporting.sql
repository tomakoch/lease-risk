-- The score table has exactly one row per held-out contract.
CREATE VIEW vintage_report AS
SELECT substr(c.vintage,1,4) AS year,
       (cast(substr(c.vintage,6,2) AS integer)-1)/3+1 AS quarter,
       count(*) AS loans, sum(c.bad24) AS events, avg(c.bad24) AS observed_rate,
       avg(s.pd_proxy) AS predicted_rate
FROM cohort c JOIN scores s USING(source_row)
GROUP BY year, quarter;

CREATE VIEW segment_report AS
SELECT c.sector, count(*) AS loans, sum(c.bad24) AS events,
       avg(c.bad24) AS observed_rate, avg(s.pd_proxy) AS predicted_rate,
       avg(p.approved) AS base_approval, sum(p.approved*p.npv) AS base_book_npv_rub
FROM cohort c JOIN scores s USING(source_row) JOIN decisions p USING(source_row)
WHERE p.scenario = 'base'
GROUP BY c.sector;

-- Cutpoints estimated on calibration, so unequal test bin sizes are expected.
CREATE VIEW calibration_report AS
SELECT risk_band, count(*) AS loans, sum(bad24) AS events,
       avg(pd_proxy) AS predicted_rate, avg(bad24) AS observed_rate,
       1.0*sum(sum(bad24)) OVER (ORDER BY risk_band DESC) /
           sum(sum(bad24)) OVER () AS cumulative_event_share_from_high_risk
FROM scores JOIN cohort USING(source_row)
GROUP BY risk_band;

-- Each group has the same candidate population; a declined deal has zero cash flow.
CREATE VIEW policy_report AS
WITH compared AS (
  SELECT d.*, c.bad24, b.approved AS original_approval
  FROM decisions d JOIN decisions b USING(source_row) JOIN cohort c USING(source_row)
  WHERE b.scenario = 'base'
), policies AS (
  SELECT *, 'approve_all' AS policy, 1 AS take FROM compared
  UNION ALL SELECT *, 'base_rule_frozen', original_approval FROM compared
  UNION ALL SELECT *, 'npv_rule', approved FROM compared
)
SELECT scenario, policy, count(*) AS candidates, sum(take) AS approved,
       avg(take) AS approval_rate, sum(take*bad24) AS historical_events_selected,
       1.0*sum(take*bad24)/nullif(sum(take),0) AS historical_event_rate_selected,
       sum(take*npv) AS portfolio_npv_rub, avg(take*npv) AS npv_per_candidate_rub,
       sum(take*npv)/nullif(sum(take),0) AS npv_per_approved_rub
FROM policies
GROUP BY scenario, policy;
