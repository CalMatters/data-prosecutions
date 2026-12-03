"""Share of each county's classified WBC active cases by severity, for a 100% stacked bar chart.

Uses the same cases and counts as 03a_severity_breakdown_detail.csv. Keeps only
Institutional, Violent and Nonviolent Crime; total_cases is the sum of those
three per county, so pct_cases sums to 1 within each county.
"""
from pathlib import Path
import runpy

BREAKDOWN = runpy.run_path(str(Path(__file__).with_name("03a_severity_breakdown.py")))
COMMON = BREAKDOWN["COMMON"]
SEVERITIES = BREAKDOWN["SEVERITIES"]


def percentages(detail):
    result = detail.loc[detail.severity.isin(SEVERITIES), ["county", "severity", "n_cases"]].copy()
    result["total_cases"] = result.groupby("county").n_cases.transform("sum")
    result["pct_cases"] = result.n_cases / result.total_cases
    return result.reset_index(drop=True)


def main():
    args = COMMON["arguments"](__doc__, "03a_severity_percentages.csv", wbc=True).parse_args()
    cases = COMMON["load_cases"](args.cases_dir, args.reports_dir, wbc=True)
    _, detail = BREAKDOWN["summarize"](cases, args.population)
    COMMON["save"](percentages(detail), args.output)


if __name__ == "__main__":
    main()
