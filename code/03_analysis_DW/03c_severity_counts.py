"""Raw FY24-25 active-case severity counts and percentage annotation data.

Uses exactly the 03a count logic: WBC cases, administrative rows excluded,
one highest-severity assignment per case. No population denominator.
The main CSV contains only chart segments; the companion percentages CSV
contains annotation values and must not be added as stacked-bar segments.
Lookup categories describe the analysis, not legal chargeability.
"""
from pathlib import Path
import runpy

COUNTS = runpy.run_path(str(Path(__file__).with_name("03a_severity_counts.py")))
COMMON = COUNTS["COMMON"]


def summarize(cases):
    counts = COUNTS["summarize"](cases)
    percentages = counts.copy()
    levels = COUNTS["SEVERITIES"] + [COUNTS["OTHER"]]
    percentages["total_cases"] = counts[levels].sum(axis=1)
    denominator = percentages["total_cases"].replace(0, float("nan"))
    for level in levels:
        percentages[f"{level} (%)"] = 100 * counts[level] / denominator
    percentages["institutional_or_nonviolent_cases"] = (
        counts["Institutional Crime"] + counts["Nonviolent Crime"]
    )
    percentages["institutional_or_nonviolent_pct_all_cases"] = (
        100 * percentages["institutional_or_nonviolent_cases"] / denominator
    )
    return counts, percentages


def main():
    args = COMMON["arguments"](__doc__, "03c_severity_counts.csv", wbc=True).parse_args()
    cases = COMMON["load_cases"](args.cases_dir, args.reports_dir, wbc=True)
    counts, percentages = summarize(cases)
    COMMON["save"](counts, args.output)
    COMMON["save"](percentages, args.output.with_name(args.output.stem + "_percentages.csv"))


if __name__ == "__main__":
    main()
