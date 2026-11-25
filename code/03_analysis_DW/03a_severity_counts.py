"""Active-case severity counts for a Datawrapper stacked horizontal bar chart.

Uses FY24-25 WBC cases and excludes source-identified administrative records.
Matches the count prototype: three lookup categories plus Other/habeas/unknown.
"""
from pathlib import Path
import runpy

import pandas as pd

COMMON = runpy.run_path(str(Path(__file__).with_name("01a_charges_pp.py")))
SEVERITIES = ["Institutional Crime", "Violent Crime", "Nonviolent Crime"]
OTHER = "Other / habeas / unknown"


def summarize(cases):
    cases = cases.loc[~cases.administrative_record & ~COMMON["prosecution_declined"](cases)].copy()
    severity = cases.max_severity.astype("string").str.strip().fillna("Unknown").replace("", "Unknown")
    unexpected = set(severity) - set(SEVERITIES + ["Other", "Habeas Corpus", "Unknown"])
    if unexpected:
        raise ValueError(f"Unrecognized severity labels: {sorted(unexpected)}")
    cases["severity"] = severity.where(severity.isin(SEVERITIES), OTHER)
    counts = pd.crosstab(cases.county, cases.severity).reindex(
        index=COMMON["COUNTIES"], columns=SEVERITIES + [OTHER], fill_value=0
    ).astype(int)
    # Keep full case totals, including unclassified cases, and order by count.
    counts = counts.loc[counts.sum(axis=1).sort_values(ascending=False, kind="stable").index]
    counts.columns.name = None
    return counts.rename_axis("county").reset_index()


def main():
    args = COMMON["arguments"](__doc__, "03a_severity_counts.csv", wbc=True).parse_args()
    cases = COMMON["load_cases"](args.cases_dir, args.reports_dir, wbc=True)
    COMMON["save"](summarize(cases), args.output)


if __name__ == "__main__":
    main()
