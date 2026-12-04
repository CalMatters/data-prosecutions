# Execution Scripts for DW Graphics 

Each script in this directory writes a CSV export to `data/outputs`. 
Each CSV export corresponds to a given graphic in Datawrapper (e.g., 
`01a_charges_pp.py` generates `01a_charges_pp.csv`, which underlies graphic 
`01a_`. 

```bash
python code/03_analysis_DW/01a_charges_pp.py
python code/03_analysis_DW/01b_total_spent_pp.py 
python code/03_analysis_DW/02a_costs_budget.py
python code/03_analysis_DW/02b_pctbudget_expenses.py
python code/03_analysis_DW/02c_cases_da_budget.py
python code/03_analysis_DW/03a_severity_breakdown.py
python code/03_analysis_DW/03b_cost_per_case_type.py
```

| Script | Datawrapper measure / layout |
| --- | --- |
| 01a | Number of cases active for each county |
| 01b | Prosecution cost per capita for each county |
| 02a | X: DA Office Budget; Y: Prosecution cost per capita for each county; label: county |
| 02b | X: Prosecution cost per capita for each county; Y: % of DA Budget from Prosecution |
| 02c | X: DA Office Budget; Y: Cases per capita |
| 03a | Breakdown of penal cases for counties (into Misdemeanor/Non-violent Felony/Violent Felony) orders |
| 03b | Comparison of case cost across county, holding case type constant |

Note:
- All dollar measures are in dollars
- Blank cells refer to NA values
- Trend lines are not calculated rigorously; do not infer causal relations from these graphics

## Inputs and Scope

- Selection of cases for a given fiscal year occurred by selecting all cases whose dates of reimbursement occurred within FY boundaries. If a case's full duration overlapped with a FY boundary, only the reimbursement forms whose dates fell within the FY boundary were selected. If a reimbursement form's date range overlapped with the FY boundaries, its full expenses were counted toward the FY. 
- Analyses referring to the dollar cost of prosecutions include administrative costs attributed to PC4750. 
- References to per-capita totals are based off of `county_average_prison_population.csv`, an average of monthly
  state-prison populations. 
- PC4750 amounts are the sum of reimbursement claims (for counties which provided PC4750 data) or revenue attributed to PC4750 from DA Offices in budget planning.
  - PC4750 Reimbursement Data was provided for: Amador; Madera; Monterey; Marin; San Bernardino; and San Diego Counties. 
  - San Diego claims come from the State Controller's (SCO) copies of the DA's Form 1A claims, whose case numbers are unredacted; forms sharing a DA or court case number are grouped as one case. In `03b` (median cost by case type), Amador's "prosecution declined" cases and San Diego's "Rejected" referrals are both dropped, so medians reflect only cases where prosecution went forward (`EXCLUDE_DECLINED_REFERRALS` in `03b_cost_per_case_type.py`; set False to keep both). Case counts, `03a` and `03c` drop Amador's declined cases but keep San Diego's rejected referrals (`EXCLUDE_SAN_DIEGO_REJECTED` in `01a_charges_pp.py` drops them).
- `01a`, `02c`, `03a` and `03c` use the WBC case files (`data_penalcases/WBC`): every case open for part of FY24-25, with forms that cross a FY boundary counted in full. `03b` uses the FY files: only forms entirely within FY24-25.
  - PC4750 Revenue was attributable in DA Budget Proposals for: Tuolumne; Imperial; and Fresno counties. 

## Budget Reference

`data/data-source/da_budgets_case_counties_2425.csv` contains a summary of DA Office Budgets for nine considered counties. 

## Severity and Offense Groups

`03a` considers the maximum severity of a case, which comprises three categories:
Institutional Crime, Violent Crime and Nonviolent Crime. It does not consider cases with:
Habeas Corpus charges; cases with charges still under active investigation as of their latest
reimbursement form; cases where charges were redacted; and cases where charges were not identifiable under 
California legislative code (e.g., potentially mis-entered).  

`03b` considers five different types of cases. The vast majority of cases across counties (>80%) will fall into one of the following groups: 

1. Low-level, non-assault: `314`, `314.1`, `4570`, `4576`, `HSC 11350/11377/11364`, `647(j)`.
2. Prison drugs/contraband: `4573` and all charges under that Penal Section (e.g., 4573.6. 4753.9)
3. Weapon possession: 4502.
4. Battery, including gassing: 4501.5, 242, 243, 243.1, 4501.1, 243.9, WIC 1768.85.
5. Aggravated assault, serious or violent felonies: 4501, 245, 187, 4500, 203, 211, 209, 220, 261, 244, 422, 136.1, 451, 192(a), 286/287(c or d), 288(a or b), and 289(a or j).

If a case could fall into multiple categories, it was grouped under the highest-everity category (e.g., a case with `PC4573` and `PC220` charges would be categorized under the `Aggravated assault, serious or violent felonies` category). 

To calculate the median cost of a case type for a county, at least *10 cases* are required. 
`_assignments.csv` considers all cases and their categories.
`_detail.csv` considers each county's median case cost, and when medians are not calculated. 
