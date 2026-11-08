"""DA budget (x) versus claimed dollars per 1,000 prisoners (y).

Budget ratios are comparisons, not evidence that receipts financed that share.
Missing budget values stay blank and are flagged, never replaced by zero.
"""
from pathlib import Path
import runpy
import warnings

import pandas as pd

COMMON = runpy.run_path(str(Path(__file__).with_name("01a_charges_pp.py")))
ROOT, BASE = COMMON["ROOT"], COMMON["BASE"]


def arguments(description, output):
    parser = COMMON["arguments"](description, output)
    parser.add_argument("--budgets", type=Path, default=ROOT / "data/data-source/da_budgets_case_counties_2425.csv")
    parser.add_argument("--manual-costs", type=Path, default=ROOT / "data/data-source/da_budgets_fresno_imperial_tuolumne.csv")
    return parser


def load_budgets(budget_file):
    budgets = pd.read_csv(budget_file)
    required = {"county", "da_budget", "fiscal_year"}
    if not required.issubset(budgets):
        raise ValueError(f"Budget reference missing columns: {required - set(budgets)}")
    if not budgets.fiscal_year.eq("2024-2025").all():
        raise ValueError("Expected FY24-25 budgets")
    budgets["county"] = budgets.county.str.strip()
    if budgets.county.isna().any() or budgets.county.eq("").any() or budgets.county.str.casefold().duplicated().any():
        raise ValueError("Missing or duplicate county budgets; use one row per county")
    budgets["da_budget"] = budgets.da_budget.map(
        lambda v: float(BASE["number"](v, "DA budget")) if pd.notna(v) and str(v).strip() else float("nan"))
    if budgets.da_budget.dropna().le(0).any():
        raise ValueError("DA budgets must be positive")
    return budgets.rename(columns={"basis": "budget_basis", "source": "budget_source"})


def add_budgets(frame, args):
    result = frame.merge(load_budgets(args.budgets), on="county", how="left", validate="one_to_one")
    result["budget_missing"] = result.da_budget.isna()
    if result.budget_missing.any():
        warnings.warn("Missing budgets: " + ", ".join(result.loc[result.budget_missing, "county"]), stacklevel=2)
    return result


def cost_summary(args):
    totals = BASE["build_summary"](args.cases_dir, args.manual_costs, args.population)
    result = add_budgets(totals, args)
    result["pct_da_budget"] = 100 * result.total_claimed_amount / result.da_budget
    return result


def main():
    args = arguments(__doc__, "02a_costs_budget.csv").parse_args()
    COMMON["save"](cost_summary(args).sort_values("da_budget"), args.output)


if __name__ == "__main__":
    main()
