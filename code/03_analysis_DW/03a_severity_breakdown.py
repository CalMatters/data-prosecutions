"""Severity-specific WBC active-case rates, with wide data and a long audit table.

Use supplied max_severity labels, not an inferred legal misdemeanor/strike status.
Other, Habeas Corpus and unknown rows remain in the audit and percentage denominator.
"""
from pathlib import Path
import runpy

import pandas as pd

COMMON = runpy.run_path(str(Path(__file__).with_name("01a_charges_pp.py")))
SEVERITIES = ["Institutional Crime", "Violent Crime", "Nonviolent Crime"]


def summarize(cases, population):
    cases = cases.loc[~cases.administrative_record & ~COMMON["prosecution_declined"](cases)].copy()
    cases["severity"] = cases.max_severity.astype("string").str.strip().fillna("Unknown").replace("", "Unknown")
    levels = SEVERITIES + sorted(set(cases.severity) - set(SEVERITIES))
    grid = pd.MultiIndex.from_product([COMMON["COUNTIES"], levels], names=["county", "severity"])
    result = cases.groupby(["county", "severity"]).size().reindex(grid, fill_value=0).rename("n_cases").reset_index()
    result["total_cases"] = result.county.map(cases.groupby("county").size())
    result["pct_all_cases"] = 100 * result.n_cases / result.total_cases
    result = COMMON["add_population"](result, population)
    result["cases_per_1000"] = 1000 * result.n_cases / result.total_pop
    wide = result.pivot(index="county", columns="severity", values="cases_per_1000").reindex(columns=SEVERITIES)
    wide.columns.name = None
    return wide.reset_index(), result


def main():
    args = COMMON["arguments"](__doc__, "03a_severity_breakdown.csv", wbc=True).parse_args()
    wide, detail = summarize(COMMON["load_cases"](args.cases_dir, args.reports_dir, wbc=True), args.population)
    COMMON["save"](wide, args.output)
    detail_path = args.output.with_name(args.output.stem + "_detail.csv")
    COMMON["save"](detail, detail_path)
    counts = detail.pivot(index="county", columns="severity", values="n_cases").reindex(columns=SEVERITIES)
    counts.columns.name = None
    COMMON["save"](counts.reset_index(), detail_path.with_name(detail_path.stem + "_wide.csv"))


if __name__ == "__main__":
    main()
