"""Select Amador analysis columns and sum recorded prosecutor hours per case.

combined_prosecutorial sums DA, Chief Assistant DA and Deputy DA hours only.
Partial readings contribute their known hours; all-missing rows remain missing.
This is not a completeness certification: step 01 already sums available hours
across reports, so missing source-report hours may be hidden in grouped values.
"""

import argparse
from pathlib import Path

import pandas as pd


PROSECUTOR_HOUR_COLUMNS = [
    "District Attorney Hours",
    "Chief Assistant D.A. Hours",
    "Deputy D.A. Hours",
]

OUTPUT_COLUMNS = [
    "county_case_number",
    "report_id",
    "subject_name",
    "total_claimed_amount",
    "District Attorney Hours",
    "combined_prosecutorial",
    "criminal_charge_code",
    "case_status",
    "date_range",
    "max_severity",
    "charge_severities",
]


def truncate_cases(frame):
    """Preserve existing columns/rows and add the sum of known prosecutor hours."""
    input_columns = [column for column in OUTPUT_COLUMNS if column != "combined_prosecutorial"]
    required = list(dict.fromkeys([*input_columns, *PROSECUTOR_HOUR_COLUMNS]))
    missing = [column for column in required if column not in frame]
    if missing:
        raise ValueError(f"Missing step-02 columns: {missing}")
    hours = pd.DataFrame(index=frame.index)
    for column in PROSECUTOR_HOUR_COLUMNS:
        values = frame[column].astype("string").str.strip().replace(
            {"": pd.NA, "NaN": pd.NA, "nan": pd.NA, "NA": pd.NA,
             "N/A": pd.NA, "<NA>": pd.NA}
        )
        hours[column] = pd.to_numeric(values, errors="raise")
    result = frame.loc[:, input_columns].copy()
    result["combined_prosecutorial"] = hours.sum(axis=1, min_count=1)
    return result.loc[:, OUTPUT_COLUMNS]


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
