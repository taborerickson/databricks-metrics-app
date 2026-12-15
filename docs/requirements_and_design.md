# Requirements and Design

All data is synthetic. The users described are illustrative.

## Business Question

What moved ARR this month, and does the calculated number match the published figure?

## Users

| User | Need |
|---|---|
| Finance leader | See headline ARR and what changed it |
| Sales or customer success leader | Find the accounts behind a change |
| Data or finance analyst | Confirm that the number matches the published figure, and explain any difference |

## Requirements

| ID | Requirement | Acceptance criteria |
|---|---|---|
| R1 | Show ARR, net new ARR, GRR and NRR for a selected month and segment | All four KPIs update with the filters. GRR and NRR show N/A when they cannot be calculated |
| R2 | Show an ARR bridge from opening to closing ARR | Opening ARR plus all movements equals closing ARR for every month and segment |
| R3 | Drill down from a movement to its accounts | The account amounts add up to the movement total in the bridge |
| R4 | Compare calculated ARR with published ARR each month | Each month shows both figures, the variance and a Pass or Fail result, using a tolerance of 1.00 USD |
| R5 | Explain a failed month | The drill-down lists the accounts behind the variance, and their amounts add up to it |
| R6 | Use one governed definition for each metric | KPI values come from the metric view, reconcile to the Gold fact table, and have definitions shown in the app |

### Access Requirement

The app reads data as its own service principal, with read access to the Gold schema only.

### Out of Scope

- Multiple currencies (all amounts are in USD)
- Forecasting
- History of account attribute changes
- Published figures by segment (published ARR is a company total, so the segment filter does not apply to the reconciliation)

## Metric Definitions

### Base rules

| Term | Definition |
|---|---|
| In scope | Subscriptions where `is_trial` is false. Trials carry no recurring commitment |
| End date | The first day the subscription is no longer active. A replacement subscription starts on the same date |
| Active at month end | `start_date` is on or before month end, and `end_date` is null or after month end |
| MRR | Sum of `mrr_amount` for active, in-scope subscriptions at month end |
| ARR | MRR x 12. Overlapping subscriptions on one account are added together |
| Trial ARR | The same calculation for active trials. For information only, and never included in ARR |
| Net new ARR | New + Reactivation + Expansion - Contraction - Churn |

### Movement Classification

Each account has exactly one movement type per month. Rules are checked in order.

| Order | Condition | Movement type | Amount |
|---|---|---|---|
| 0 | First month of data | Opening balance | 0 |
| 1 | Prior = 0 and current = 0 | None | 0 |
| 2 | Prior = 0, current > 0, no earlier ARR | New | Current |
| 3 | Prior = 0, current > 0, has earlier ARR | Reactivation | Current |
| 4 | Prior > 0 and current = 0 | Churn | Prior |
| 5 | Current > prior | Expansion | Current - prior |
| 6 | Current < prior | Contraction | Prior - current |
| 7 | Current = prior | No change | 0 |

- Amounts are stored as positive values.
- In the first month, `opening_arr` equals `closing_arr`. The ARR bridge starts in the second month.
- "Earlier ARR" means ARR in any previous month of this dataset.

### Roll-Forward Check

This must hold for every account and month:

```text
Closing ARR = Opening + New + Reactivation + Expansion - Contraction - Churn
```

### Retention

Retention compares two points in time, 12 months apart. It includes only accounts that had ARR 12 months ago.

```text
GRR = SUM(smaller of ARR now and ARR 12 months ago) / SUM(ARR 12 months ago)
NRR = SUM(ARR now) / SUM(ARR 12 months ago)
```

- Both show N/A for the first 12 months of data, or when the denominator is 0.
- Movements that happen and reverse between the two points do not appear in the result.

### Aggregation Rules

| Measure | Across accounts | Across months |
|---|---|---|
| ARR (a balance) | Sum | Never sum. Use the latest month |
| Movements (a flow) | Sum | Sum |
| GRR and NRR (ratios) | Recalculate from components | Never sum or average |

## Table Design

All objects are in the `metric_app_poc` catalog.

### Objects and Grain

| Object | Grain |
|---|---|
| `bronze.accounts_raw` | One row per account |
| `bronze.subscriptions_raw` | One row per subscription |
| `bronze.published_arr_raw` | One row per month |
| `silver.accounts` | One row per account |
| `silver.subscriptions` | One row per subscription |
| `silver.published_arr` | One row per month |
| `gold.dim_account` | One row per account |
| `gold.fact_arr_monthly` | One row per account per month |
| `gold.mv_arr_metrics` | Metric view over the fact table and account dimension |
| `gold.vw_arr_reconciliation` | One row per month |

### Bronze and Silver

Bronze stores source values as strings, plus `_loaded_at` and `_source`. Silver keeps the same grain and applies these types:

| Table | Columns |
|---|---|
| `accounts` | `account_id` STRING, `account_name` STRING, `segment` STRING, `region` STRING, `created_date` DATE |
| `subscriptions` | `subscription_id` STRING, `account_id` STRING, `is_trial` BOOLEAN, `start_date` DATE, `end_date` DATE, `mrr_amount` DECIMAL(18,2) |
| `published_arr` | `month` DATE, `published_arr` DECIMAL(18,2) |

Silver checks:

- Keys are unique and not null
- Every subscription belongs to a known account
- `mrr_amount` is not negative
- `end_date` is null or after `start_date`
- Required dates, amounts and flags convert successfully

### Gold: `dim_account`

| Column | Type | Description |
|---|---|---|
| `account_id` | STRING | Primary key |
| `account_name` | STRING | Synthetic account name |
| `segment` | STRING | Current customer segment |
| `region` | STRING | Current region |
| `created_date` | DATE | Date the account was created |

### Gold: `fact_arr_monthly`

Every account has a row for every month, including months with zero ARR.

| Column | Type | Description |
|---|---|---|
| `month` | DATE | First day of the month. Balances are measured at month end |
| `account_id` | STRING | Foreign key to `dim_account` |
| `opening_arr` | DECIMAL(18,2) | Closing ARR of the previous month |
| `new_arr` | DECIMAL(18,2) | New movement |
| `reactivation_arr` | DECIMAL(18,2) | Reactivation movement |
| `expansion_arr` | DECIMAL(18,2) | Expansion movement |
| `contraction_arr` | DECIMAL(18,2) | Contraction movement, stored as positive |
| `churn_arr` | DECIMAL(18,2) | Churn movement, stored as positive |
| `closing_arr` | DECIMAL(18,2) | ARR at month end |
| `movement_type` | STRING | One type from the Movement Classification table |
| `arr_12m_ago` | DECIMAL(18,2) | ARR 12 months earlier. Null for the first 12 months |
| `retained_arr_12m` | DECIMAL(18,2) | Smaller of `closing_arr` and `arr_12m_ago`. Null for the first 12 months |
| `trial_arr` | DECIMAL(18,2) | Trial ARR, for information only. Not included in `closing_arr` |

### Gold: `vw_arr_reconciliation`

| Column | Description |
|---|---|
| `month` | First day of the month |
| `calculated_arr` | Sum of `closing_arr` |
| `published_arr` | Published figure |
| `variance` | Published ARR minus calculated ARR |
| `variance_pct` | Variance divided by calculated ARR |
| `trial_arr` | Sum of `trial_arr` |
| `check_status` | Pass when the absolute variance is 1.00 USD or less, otherwise Fail |
| `variance_cause` | None, Trials included, or Unexplained |

`variance_cause` is "Trials included" when a failed month's variance matches trial ARR within the same tolerance.

## Synthetic Data

- About 120 accounts over 24 months, December 2024 to November 2026
- About 2,880 rows in the fact table
- A fixed random seed, so every run gives the same business data
- Inconsistent raw formats, so the Silver layer has real standardization to do

**Planted variance:** the published ARR for September 2026 deliberately includes trial subscriptions. It is a planted test case that shows how the reconciliation finds and explains a difference. It is not a real finding.

## Design Decisions

| Decision | Reason |
|---|---|
| One row per account per month, including zeros | Churn and reactivation are visible only when zero months exist |
| Store `arr_12m_ago` and `retained_arr_12m` | GRR and NRR become ratios of sums, with no account-level logic in the app |
| Store `trial_arr` separately from ARR | The app can explain a trial-related variance without access to Bronze or Silver |
| Keep only current account attributes | Simpler, but past months are reported under an account's current segment |
| Show published figures through a Gold view | The app does not need direct access to the Silver table |



