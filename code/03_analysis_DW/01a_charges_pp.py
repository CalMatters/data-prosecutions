"""Active WBC case rows per 1,000 prisoners; forms selected before grouping.

Also supplies the common case loader to the other numbered analysis scripts.
Missing case numbers remain separate upstream proxy cases, not unique people.
Source-identified administrative forms are not counted as individual cases.
"""
import argparse
from pathlib import Path
import re
import runpy

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
BASE = runpy.run_path(str(Path(__file__).with_name("01b_total_spent_pp.py")))
COUNTIES = list(BASE["CASE_FILES"])
SOURCES = dict(zip(COUNTIES, ["Amador", "Madera", "marin", "monterey", "SB", "sandiego"]))


def arguments(description, output, *, wbc=False):
    parser = argparse.ArgumentParser(description=description)
    default_cases = ROOT / "data/data-extracts/data_penalcases"
    parser.add_argument("--cases-dir", type=Path, default=default_cases / "WBC" if wbc else default_cases)
    parser.add_argument("--reports-dir", type=Path, default=ROOT / "data/data-extracts/data-extracts-reports")
    parser.add_argument("--population", type=Path, default=ROOT / "data/data-source/ca_doc/county_average_prison_population.csv")
    parser.add_argument("--output", type=Path, default=ROOT / "data/outputs" / output)
    return parser


def load_cases(cases_dir, reports_dir, *, wbc=False):
    frames = []
    for county, filename in BASE["CASE_FILES"].items():
        if wbc:
            filename = filename.removesuffix(".csv") + "_WBC.csv"
        frame = pd.read_csv(cases_dir / filename, dtype={"county_case_number": "string"})
        required = {"county_case_number", "report_id", "total_claimed_amount", "criminal_charge_code", "max_severity"}
        if not required.issubset(frame):
            raise ValueError(f"{filename}: missing {required - set(frame)}")
        ids = frame.county_case_number.str.strip().replace("", pd.NA)
        if ids.dropna().duplicated().any() or frame.report_id.isna().any():
            raise ValueError(f"{county}: duplicate case numbers or absent report IDs")
        # Validate dates and amounts, accepting Amador's month-only date_range.
        BASE["case_total"](frame, county)
        source = pd.read_csv(reports_dir / f"{SOURCES[county]}_priority_claims.csv", dtype=str)
        if source.report_id.duplicated().any():
            raise ValueError(f"{county}: duplicate source report IDs")
        source_ids = set(source.report_id)
        types = source.get("row_type", pd.Series("", index=source.index)).fillna("")
        administrative = set(source.loc[types.str.contains("administrative", case=False), "report_id"])
        row_ids = frame.report_id.map(lambda value: set(str(value).split(", ")))
        if any(not values.issubset(source_ids) for values in row_ids):
            raise ValueError(f"{county}: case report IDs do not reconcile to source claims")
        if any(values & administrative and not values.issubset(administrative) for values in row_ids):
            raise ValueError(f"{county}: administrative and case forms mixed in a grouped row")
        frame["county"] = county
        frame["missing_case_number"] = ids.isna()
        frame["administrative_record"] = row_ids.map(lambda values: bool(values & administrative))
        frame["analysis_case_id"] = [f"{county}:{i}" for i in range(len(frame))]
        frame["total_claimed_amount"] = frame.total_claimed_amount.map(
            lambda value: float(BASE["number"](value, f"{county} amount")))
        frames.append(frame)
    return pd.concat(frames, ignore_index=True)


def add_population(frame, path):
    pop = pd.read_csv(path).rename(columns={BASE["POPULATION_COLUMN"]: "total_pop"})
    pop["county"] = pop.county.str.strip()
    if pop.county.duplicated().any():
        raise ValueError("Duplicate population counties")
    result = frame.merge(pop[["county", "total_pop"]], on="county", how="left", validate="many_to_one")
    if result.total_pop.isna().any() or not result.total_pop.gt(0).all():
        raise ValueError("Missing or nonpositive population denominator")
    return result


# SAN DIEGO REJECTED REFERRALS (prepared 2026-12-04; OFF pending editor review).
# San Diego DA forms report "Reject"/"Rejected" for referrals the DA declined to
# file, comparable to Amador's "prosecution declined". Set True to exclude San
# Diego cases whose every reported status is Reject/Rejected wherever Amador's
# declined cases are excluded (03a/03c, case counts). A case with any other
# status (e.g. "Reject | Issue") stays in. 03b has its own switch
# (EXCLUDE_DECLINED_REFERRALS) and keeps both counties' declined cases.
EXCLUDE_SAN_DIEGO_REJECTED = False


def san_diego_rejected(cases):
    """San Diego cases whose every status is Reject or Rejected."""
    statuses = cases.case_status.astype("string").fillna("").str.split(r"\s*\|\s*")
    rejected = statuses.map(lambda values: bool([v for v in values if v.strip()]) and all(
        re.fullmatch(r"reject(ed)?", v.strip(), re.I) for v in values if v.strip()))
    return cases.county.eq("San Diego") & rejected.astype(bool)


def prosecution_declined(cases):
    """Exclude Amador cases explicitly reported as prosecution declined
    (and San Diego rejected referrals when EXCLUDE_SAN_DIEGO_REJECTED is True)."""
    declined = cases.county.eq("Amador") & cases.case_status.astype("string").str.contains(
        r"\bPROSECUTION\s+DECLINED\b", case=False, na=False
    )
    if EXCLUDE_SAN_DIEGO_REJECTED:
        declined |= san_diego_rejected(cases)
    return declined


def case_summary(cases, *, exclude_declined=False):
    summary = cases.groupby("county", sort=False).agg(
        input_rows=("analysis_case_id", "size"),
        administrative_rows_excluded=("administrative_record", "sum"))
    excluded = cases.administrative_record.copy()
    if exclude_declined:
        declined = prosecution_declined(cases) & ~cases.administrative_record
        summary["prosecution_declined_cases_excluded"] = declined.groupby(cases.county).sum()
        excluded |= declined
    eligible = cases.loc[~excluded]
    counts = eligible.groupby("county").agg(
        total_cases=("analysis_case_id", "size"),
        cases_without_case_number=("missing_case_number", "sum"))
    return summary.join(counts).fillna(0).reset_index()


def save(frame, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False, na_rep="")
    print(f"Saved {len(frame)} rows: {path}")


def main():
    args = arguments(__doc__, "01a_charges_pp.csv", wbc=True).parse_args()
    result = add_population(case_summary(load_cases(args.cases_dir, args.reports_dir, wbc=True),
                                        exclude_declined=True), args.population)
    result["cases_per_1000"] = result.total_cases / result.total_pop * 1000
    save(result.sort_values("cases_per_1000", ascending=False), args.output)


if __name__ == "__main__":
    main()
