"""Claimed dollars and share of DA budget; includes per-1,000 alternative x-axis.

The PDF title says raw expenses but its scale uses population-normalized costs.
Both total_claimed_amount and cost_per_1000 are exported, in dollars (not thousands).
"""
from pathlib import Path
import runpy

BUDGET = runpy.run_path(str(Path(__file__).with_name("02a_costs_budget.py")))


def main():
    args = BUDGET["arguments"](__doc__, "02b_pctbudget_expenses.csv").parse_args()
    result = BUDGET["cost_summary"](args)
    BUDGET["COMMON"]["save"](result.sort_values("pct_da_budget", ascending=False), args.output)


if __name__ == "__main__":
    main()
