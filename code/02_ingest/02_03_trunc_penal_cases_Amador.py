"""Select reader-facing columns from an Amador step-02 CSV without changing rows."""

import argparse
from pathlib import Path

import pandas as pd


OUTPUT_COLUMNS = [
    "county_case_number",
    "report_id",
    "subject_name",
    "total_claimed_amount",
    "District Attorney Hours",
    "criminal_charge_code",
    "case_status",
    "date_range",
    "max_severity",
    "charge_severities",
]


def truncate_cases(frame):
    """Match the analysis-table schema, retaining both severity summary columns."""
    missing = [column for column in OUTPUT_COLUMNS if column not in frame]
    if missing:
        raise ValueError(f"Missing step-02 columns: {missing}")
    return frame.loc[:, OUTPUT_COLUMNS].copy()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="All-period or FY CSV from step 02.")
    parser.add_argument("--output", type=Path, required=True, help="Separate reader-facing CSV path.")
    args = parser.parse_args()
    if args.input.resolve() == args.output.resolve() or (
        args.output.exists() and args.input.samefile(args.output)
    ):
        parser.error("Input and output must differ; preserve the step-02 audit file.")
    # Preserve identifiers, numeric text and literal NA values without inference.
    frame = pd.read_csv(args.input, dtype=str, keep_default_na=False)
    result = truncate_cases(frame)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    result.to_csv(args.output, index=False)
    print(f"{args.output}: {len(result)} cases, {len(result.columns)} columns; no rows filtered")


if __name__ == "__main__":
    main()
