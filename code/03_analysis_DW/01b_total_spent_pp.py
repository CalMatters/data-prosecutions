"""Export FY24-25 claimed reimbursement dollars per 1,000 state prisoners.

Use claim-period-filtered *_2425.csv inputs, never lifetime *_all.csv totals.
Default FY outputs include only forms entirely within FY, without proration.
Claimed amounts are not necessarily amounts paid or the full cost of prosecution.
The denominator is the county's average state-prison population, Jul 2024-Jun 2025.
"""

import argparse
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re
import warnings

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
CASE_FILES = {
    "Amador": "amador_cases_penalcode_2425.csv",
    "Madera": "madera_cases_penalcode_2425.csv",
    "Marin": "marin_cases_penalcode_2425.csv",
    "Monterey": "monterey_cases_penalcode_2425.csv",
    "San Bernardino": "sanbernardino_cases_penalcode_2425.csv",
    "San Diego": "sandiego_cases_penalcode_2425.csv",
}
POPULATION_COLUMN = "avg_prison_population_jul2024_jun2025"
COST_COLUMN = "Total 4750 Costs for FY24-25"
MONTHS = {name: i for i, names in enumerate([
    [], ["jan", "january"], ["feb", "february"], ["mar", "march"],
    ["apr", "april"], ["may"], ["jun", "june"], ["jul", "july"],
    ["aug", "august"], ["sep", "sept", "september"], ["oct", "october"],
    ["nov", "november"], ["dec", "december"],
]) for name in names}


def number(value, label):
    text = str(value).strip().replace("$", "").replace(",", "")
    if text.startswith("(") and text.endswith(")"):
        text = "-" + text[1:-1]
    try:
        result = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"Missing/invalid numeric value in {label}: {value!r}") from exc
    if not result.is_finite():
        raise ValueError(f"Nonfinite value in {label}: {value!r}")
    return result


def case_total(frame, county):
    required = {"total_claimed_amount"}
    if not required.issubset(frame):
        raise ValueError(f"{county}: FY case file requires {sorted(required)}")
    if frame.empty:
        raise ValueError(f"{county}: empty case file; cannot assume zero costs")
    if "county" in frame and not frame.county.str.strip().str.casefold().eq(county.casefold()).all():
        raise ValueError(f"{county}: county column disagrees with filename")
    if "case_id" in frame and (frame.case_id.isna().any() or frame.case_id.eq("").any() or not frame.case_id.is_unique):
        raise ValueError(f"{county}: missing or duplicate case_id")
    if {"start_date", "end_date"}.issubset(frame):
        start = pd.to_datetime(frame.start_date, format="mixed", errors="raise")
        end = pd.to_datetime(frame.end_date, format="mixed", errors="raise")
    elif "date_range" in frame:
        # Amador step 03 retains only month-level ranges; selection happened upstream.
        dates = frame.date_range.str.extract(r"^\s*(\d{1,2}/\d{4})\s*-\s*(\d{1,2}/\d{4})\s*$")
        start = pd.to_datetime(dates[0], format="%m/%Y", errors="raise")
        end = pd.to_datetime(dates[1], format="%m/%Y", errors="raise") + pd.offsets.MonthEnd(0)
    else:
        raise ValueError(f"{county}: FY case file requires start/end dates or date_range")
    if not (start.le("2025-06-30") & end.ge("2024-07-01") & end.ge(start)).all():
        raise ValueError(f"{county}: dates do not overlap FY24-25 or are invalid; regenerate FY output before grouping")
    return sum((number(v, f"{county} claimed amount") for v in frame.total_claimed_amount), Decimal(0))


def manual_totals(frame):
    """Distinguish monthly detail from annual totals using the source's third column."""
    required = {COST_COLUMN, "DA Budget FY24-25"}
    if not required.issubset(frame):
        raise ValueError(f"Manual source requires {sorted(required)}")
    frame = frame.copy()
    frame["county"] = frame.iloc[:, 0].astype("string").str.strip().replace("", pd.NA).ffill()
    totals, monthly = {}, {}
    for _, row in frame.iterrows():
        county = row["county"]
        if pd.isna(county):
            raise ValueError("Manual cost row lacks a county")
        amount = number(row[COST_COLUMN], f"{county} manual costs")
        label = str(row["DA Budget FY24-25"]).strip()
        match = re.fullmatch(r"([A-Za-z]+)\s+(\d{4})", label)
        if match and match[1].casefold() in MONTHS:
            month, year = MONTHS[match[1].casefold()], int(match[2])
            period = (year, month)
            if not (2024, 7) <= period <= (2025, 6):
                raise ValueError(f"{county}: manual month outside FY24-25: {label}")
            details = monthly.setdefault(county, {})
            if period in details:
                raise ValueError(f"{county}: duplicate manual month {label}")
            details[period] = amount
        else:
            number(label, f"{county} annual-row budget")  # Validate row type; budget is NOT the numerator.
            if county in totals:
                raise ValueError(f"{county}: duplicate annual cost row")
            totals[county] = amount
    if not {"Fresno", "Imperial", "Tuolumne"}.issubset(totals):
        raise ValueError("Expected one annual cost total each for Fresno, Imperial and Tuolumne")
    for county, details in monthly.items():
        if county not in totals or len(details) != 12 or sum(details.values()) != totals[county]:
            raise ValueError(f"{county}: monthly detail does not reconcile to the annual total")
    return totals


def build_summary(cases_dir, manual_file, population_file):
    read = lambda path: pd.read_csv(path, dtype=str, keep_default_na=False)
    totals = {county: case_total(read(cases_dir / filename), county) for county, filename in CASE_FILES.items()}
    totals.update(manual_totals(read(manual_file)))
    population = read(population_file)
    population["county"] = population["county"].str.strip()
    if population.county.str.casefold().duplicated().any():
        raise ValueError("Population file has duplicate county rows")
    populations = dict(zip(population.county, population[POPULATION_COLUMN]))
    rows = []
    for county, amount in totals.items():
        if county not in populations:
            if county not in CASE_FILES and county not in {"Fresno", "Imperial", "Tuolumne"}:
                warnings.warn(f"{county}: retaining manual amount {amount}; population and per-capita rate are missing", stacklevel=2)
                rows.append({"county": county, "total_claimed_amount": float(amount),
                             "total_pop": float("nan"), "cost_per_1000": float("nan")})
                continue
            raise ValueError(f"Missing prison population for {county}")
        pop = number(populations[county], f"{county} population")
        if pop <= 0:
            raise ValueError(f"{county}: population must be positive")
        rows.append({"county": county, "total_claimed_amount": float(amount),
                     "total_pop": float(pop), "cost_per_1000": float(amount / pop * 1000)})
    return pd.DataFrame(rows).sort_values(["cost_per_1000", "county"], ascending=[False, True]).reset_index(drop=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases-dir", type=Path, default=ROOT / "data/data-extracts/data_penalcases")
    parser.add_argument("--manual-costs", type=Path, default=ROOT / "data/data-source/da_budgets_fresno_imperial_tuolumne.csv")
    parser.add_argument("--population", type=Path, default=ROOT / "data/data-source/ca_doc/county_average_prison_population.csv")
    parser.add_argument("--output", type=Path, default=ROOT / "data/data-analysis/01b_total_spent_pp.csv")
    args = parser.parse_args()
    inputs = [args.cases_dir / filename for filename in CASE_FILES.values()] + [args.manual_costs, args.population]
    if any(args.output.resolve() == path.resolve() or (args.output.exists() and path.exists() and args.output.samefile(path)) for path in inputs):
        parser.error("Output must not overwrite a source file")
    summary = build_summary(args.cases_dir, args.manual_costs, args.population)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    summary.to_csv(args.output, index=False)
    print(summary.to_string(index=False))
    print(f"Saved {len(summary)} counties to {args.output}; FY24-25 claimed/manual costs, not confirmed payments.")


if __name__ == "__main__":
    main()
