"""DA budget (x) versus case rows per 1,000 prisoners (y); six case-data counties."""
from pathlib import Path
import runpy

BUDGET = runpy.run_path(str(Path(__file__).with_name("02a_costs_budget.py")))
COMMON = BUDGET["COMMON"]


def main():
    args = BUDGET["arguments"](__doc__, "02c_cases_da_budget.csv").parse_args()
    cases = COMMON["load_cases"](args.cases_dir, args.reports_dir)
    result = COMMON["add_population"](COMMON["case_summary"](cases), args.population)
    result["cases_per_1000"] = result.total_cases / result.total_pop * 1000
    result = BUDGET["add_budgets"](result, args)
    COMMON["save"](result.sort_values("da_budget"), args.output)


if __name__ == "__main__":
    main()
