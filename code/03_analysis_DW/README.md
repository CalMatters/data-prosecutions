# Datawrapper Exports

Run these scripts from the repository root; defaults also work from other working
directories. Each writes a CSV to `data/outputs`. No chart service or notebook is
required. The scripts reuse functions in the existing numbered scripts rather
than requiring an additional helper module. Keep the numbered files together.

```bash
python code/03_analysis_DW/01a_charges_pp.py
python code/03_analysis_DW/01b_total_spent_pp.py --output data/outputs/01b_total_spent_pp.csv
python code/03_analysis_DW/02a_costs_budget.py
python code/03_analysis_DW/02b_pctbudget_expenses.py
python code/03_analysis_DW/02c_cases_da_budget.py
python code/03_analysis_DW/03a_severity_breakdown.py
python code/03_analysis_DW/03b_cost_per_case_type.py
```

| Script | Datawrapper measure / layout |
| --- | --- |
| 01a | County and `cases_per_1000`; six case-data counties |
| 01b | County and `cost_per_1000`; includes manual county totals |
| 02a | X: `da_budget`; Y: `cost_per_1000`; label: county |
| 02b | X: `total_claimed_amount`; Y: `pct_da_budget`. Use `cost_per_1000` instead for the PDF's population-normalized variant |
| 02c | X: `da_budget`; Y: `cases_per_1000`; six case-data counties |
| 03a | County rows, three severity columns containing cases per 1,000 prisoners |
| 03b | Five offense-group rows, six county columns containing eligible medians |

All dollar measures are dollars, not thousands. Percentage values use 0-100,
not 0-1. Blank cells mean unknown or suppressed, not zero. No trend line is
calculated and no causal relationship is inferred from the descriptive tables.

## Inputs and Scope

- Read only the six explicit `*_cases_penalcode_2425.csv` files in
  `data/data-extracts/data_penalcases`; never glob audit backups or all-period files.
- FY selection happened upstream at individual-form level. Include full amounts
  of forms overlapping July 1, 2024 through June 30, 2025, then group by case.
  Costs are not day-prorated and are not necessarily incurred exclusively in FY.
- Case-count and per-case analyses check original `priority_claims.csv` report
  IDs and exclude rows consisting of source-identified administrative forms.
  Mixed administrative/individual-case rows cause an error for review.
- Missing case-number rows remain separate proxy cases as established upstream.
  They are not confirmed unique people; counts may overstate distinct cases.
  `01a` and `02c` report their number and administrative exclusions.
- Dollar-total analyses (01b, 02a, 02b) retain administrative amounts, matching
  the established total-claims numerator. They do not infer case counts for
  counties supplied only as manual annual totals.
- Population uses `county_average_prison_population.csv`, an average of monthly
  state-prison counts, not county resident population.
- Amounts are claims or the supplied manual budget/revenue figures, not uniformly
  confirmed reimbursement receipts. Kings' supplied figure is a requested amount.

## Budget Reference

`data/data-source/da_budgets_case_counties_2425.csv` is the single budget source
for all ten counties, including Madera, Fresno, Imperial, Tuolumne and Kings.
The optional `source` column is exported as `budget_source`; blank URLs are
accepted. Missing budgets remain visible and flagged, with budget-dependent
coordinates blank. The separate manual county file supplies reimbursement
amounts only, not budgets. Review proposed/adopted/actual bases for comparability.

## Severity and Offense Groups

03a uses `max_severity` as supplied: Institutional Crime, Violent Crime and
Nonviolent Crime. It does not relabel these as legally verified felonies,
misdemeanors or strikes. Its `_detail.csv` retains Other, Habeas Corpus and Unknown;
`pct_all_cases` includes these rows in the denominator. Missing categories have
zero counts rather than disappearing.

03b follows the prior "penal code mapping" conversation, incorporating the
user's current `647(j)` family rule:

1. Low-level non-assault: 314, 314.1, 4570, 4576, HSC 11350/11377/11364, 647(j).
2. Prison drugs/contraband: 4573 and decimal sections in that family.
3. Weapon possession: 4502.
4. Battery, including gassing: 4501.5, 242, 243, 243.1, 4501.1, 243.9, WIC 1768.85.
5. Aggravated assault / serious or violent felonies: 4501, 245, plus the prior
   explicit qualifying scheme: 187, 4500, 203, 211, 209, 220, 261, 244, 422,
   136.1, 451, 192(a), 286/287(c or d), 288(a or b), and 289(a or j).

The last matching group wins. Decimal sections and readable subdivisions are
preserved; 4501.1 is not 4501. Attempt or enhancement codes alone do not assign a
case to the final group. Explicit non-PC namespaces cannot match PC offenses;
unprefixed codes and legacy PC-prefixed HSC/WIC citations remain supported.
The groups are analytical pools, not a complete statutory determination; broad
roots and wobbler classifications include assumptions. Unmatched cases are not
silently forced into a group. Original codes remain in the `_assignments.csv`.

Medians require **at least 10 nonmissing amounts** (override with `--min-n`).
No largest-case trimming is performed: taking a median does not discard a row.
`_detail.csv` includes unsuppressed medians, counts and suppression flags;
`_assignments.csv` includes all case rows, matches, selections and exclusions.
All six county columns remain present even if every point is suppressed.

## Options and Checks

Run any script with `--help` for input/output overrides. Budget scripts accept
`--budgets` and `--manual-costs`. County counts and offense analyses also accept
`--reports-dir` for administrative-row checks. These exporters never modify the
input case or claim files. Tests remain local under the ignored `tests/` folder:

```bash
python -m unittest discover -s tests -p test_datawrapper_analysis.py -v
```
