-- A row is a funded loan. Calendar month of first disbursement is month 1.
-- Keep post-decision fields confined to eligibility checks and target construction.
CREATE TABLE cohort AS
WITH dates AS (
    SELECT *, date(FirstDisbursementDate,'start of month') AS vintage,
           (cast(strftime('%Y',ChargeOffDate) AS integer) -
            cast(strftime('%Y',FirstDisbursementDate) AS integer)) * 12 +
           cast(strftime('%m',ChargeOffDate) AS integer) -
           cast(strftime('%m',FirstDisbursementDate) AS integer) + 1 AS loss_month
    FROM raw
    WHERE FirstDisbursementDate IS NOT NULL AND GrossApproval > 0
      AND date(ApprovalDate,'start of month') <= date(FirstDisbursementDate,'start of month')
      AND (ChargeOffDate IS NULL OR ChargeOffDate >= FirstDisbursementDate)
      AND (LoanStatus != 'CHGOFF' OR ChargeOffDate IS NOT NULL)
)
SELECT source_row, vintage, GrossApproval AS amount_usd,
       coalesce(BusinessType,'UNKNOWN') AS legal_form,
       CASE substr(NaicsCode,1,2) WHEN '23' THEN 'construction'
            WHEN '48' THEN 'transport' WHEN '49' THEN 'transport'
            ELSE 'manufacturing' END AS sector,
       substr(NaicsCode,1,3) AS industry,
       CASE ProcessingMethod WHEN 'SBA Express Program' THEN 'express'
            WHEN 'Preferred Lenders Program' THEN 'preferred'
            WHEN '7a General' THEN 'general' ELSE 'other' END AS program,
       CASE WHEN loss_month BETWEEN 1 AND 24 THEN loss_month END AS event_month,
       CASE WHEN loss_month BETWEEN 1 AND 24 THEN 1 ELSE 0 END AS bad24,
       CASE WHEN vintage < '2013-01-01' THEN 'train'
            WHEN vintage BETWEEN '2015-01-01' AND '2015-12-01' THEN 'calibration'
            WHEN vintage BETWEEN '2018-01-01' AND '2019-09-01' THEN 'test'
            ELSE 'gap' END AS split
FROM dates
WHERE date(vintage,'+24 months','-1 day') <= '2026-09-30';
CREATE UNIQUE INDEX loan_key ON cohort(source_row);
