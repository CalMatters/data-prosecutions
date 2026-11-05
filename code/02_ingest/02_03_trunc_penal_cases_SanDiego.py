"""Export San Diego's reader-facing table without changing rows or cell values."""

import argparse
from pathlib import Path

import pandas as pd

ANALYSIS_COLUMNS = [
    "county_case_number", "report_id", "subject_name", "total_claimed_amount",
    "da_hours", "criminal_charge_code", "case_status", "start_date", "end_date",
    "date_range", "max_severity", "charge_severities",
]


def truncate_cases(frame):
    missing = [column for column in ANALYSIS_COLUMNS if column not in frame]
    if missing:
        raise ValueError(f"Missing step-02 columns: {missing}")
    return frame.loc[:, ANALYSIS_COLUMNS].copy()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.input.resolve() == args.output.resolve() or (
        args.output.exists() and args.input.samefile(args.output)
    ):
        parser.error("Input and output must differ; preserve the step-02 audit file.")
    result = truncate_cases(pd.read_csv(args.input, dtype=str, keep_default_na=False))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    result.to_csv(args.output, index=False)
    print(f"{args.output}: {len(result)} cases, {len(result.columns)} columns; no rows filtered")


if __name__ == "__main__":
    main()
