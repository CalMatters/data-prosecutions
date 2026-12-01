"""DRAFT: 03b medians restricted to a common 10-month window (Jul 2024 - Apr 2025).

Monterey supplied no forms after 4/30/2025, so its FY24-25 medians cover 10 months.
This script recomputes every county's case totals over the same window, under
several rules for forms that straddle the cutoff, and compares the medians with 03b.

Case totals are rescaled, not rebuilt: a case's windowed total is its 03b total
times (windowed form dollars / all form dollars). That keeps upstream manual
amount fixes (e.g. Amador) intact.

Policies (weight given to each form):
  fy       every form counts (reproduces 03b; used as a check)
  strict   form counts only if it ends on/before the cutoff
  prorate  form counts by share of its days on/before the cutoff
  start    form counts in full if it starts on/before the cutoff
Cases with $0 inside the window drop out (no billed activity in the window).

Outputs (--policy, default strict, sets the published figures; strict matches the
FY files' rule of counting only forms entirely inside the period, unprorated):
  03b_cost_per_case_type_10m.csv              display medians, same shape as 03b
  03b_cost_per_case_type_10m_detail.csv       county x group n and median
  03b_cost_per_case_type_10m_assignments.csv  one row per case; feeds the strip graphic
  03b_cost_per_case_type_10m_policies.csv     medians under every policy, vs 03b
  03b_cost_per_case_type_10m_coverage.csv     FY dollars on each side of the cutoff
"""
from pathlib import Path
import runpy

import pandas as pd

HERE = Path(__file__).resolve().parent
COMMON = runpy.run_path(str(HERE / "01a_charges_pp.py"))
B03 = runpy.run_path(str(HERE / "03b_cost_per_case_type.py"))
POLICIES = ["fy", "strict", "prorate", "start"]
FY_START = pd.Timestamp("2024-07-01")


def batch_billing_month(frame):
    """Mirror of 02_01.assign_batch_billing_month: Amador forms dated by their batch's modal month."""
    period = pd.to_numeric(frame.year, errors="coerce") * 100 + pd.to_numeric(frame.month, errors="coerce")
    batch = period.groupby(frame.source_file).agg(lambda s: s.mode().iloc[0] if s.notna().any() else float("nan"))
    period = frame.source_file.map(batch)
    start = pd.to_datetime((period // 100).astype("Int64").astype(str) + "-"
                           + (period % 100).astype("Int64").astype(str).str.zfill(2) + "-01", errors="coerce")
    return start, start + pd.offsets.MonthEnd(0)


def load_forms(reports_dir):
    frames = []
    for county, src in COMMON["SOURCES"].items():
        s = pd.read_csv(reports_dir / f"{src}_priority_claims.csv", dtype=str)
        if county == "Amador":
            start, end = batch_billing_month(s)
        else:
            start, end = pd.to_datetime(s.start_date, errors="coerce"), pd.to_datetime(s.end_date, errors="coerce")
        amt = pd.to_numeric(s.total_claimed_amount.str.replace(r"[,$\s]", "", regex=True), errors="coerce")
        frames.append(pd.DataFrame({"county": county, "report_id": s.report_id, "form_start": start, "form_end": end, "amt": amt}))
    return pd.concat(frames, ignore_index=True)


def form_weights(forms, cutoff):
    s, e = forms.form_start, forms.form_end
    days = (e - s).dt.days + 1
    inside = ((e.clip(upper=cutoff) - s.clip(lower=FY_START)).dt.days + 1).clip(lower=0)
    undated = s.isna() | e.isna()
    w = pd.DataFrame({
        "fy": 1.0,
        "strict": e.le(cutoff).astype(float),
        "prorate": (inside / days).clip(0, 1),
        "start": s.le(cutoff).astype(float),
    }, index=forms.index)
    w[undated] = 1.0  # undated forms kept in full; counted in coverage table
    w["status"] = "ends by cutoff"
    w.loc[s.gt(cutoff), "status"] = "starts after cutoff"
    w.loc[s.le(cutoff) & e.gt(cutoff), "status"] = "straddles cutoff"
    w.loc[undated, "status"] = "undated (kept)"
    return w


def windowed_cases(cases, forms, policy):
    key = forms.county + "|" + forms.report_id
    amt, wt = forms.amt.set_axis(key), forms[policy].set_axis(key)
    out = cases.copy()
    share = []
    for county, ids in zip(out.county, out.report_id.astype(str).str.split(", ")):
        k = [f"{county}|{i}" for i in ids]
        full = amt.reindex(k).sum()
        share.append((amt.reindex(k) * wt.reindex(k)).sum() / full if full else 1.0)
    out["window_share"] = share
    out["fy_claimed_amount"] = out.total_claimed_amount
    out["total_claimed_amount"] = out.total_claimed_amount * out.window_share
    return out[out.window_share.gt(0)]


def main():
    parser = COMMON["arguments"](__doc__, "03b_cost_per_case_type_10m.csv")
    parser.add_argument("--cutoff", default="2025-04-30", help="Last day of the window (inclusive)")
    parser.add_argument("--min-n", type=int, default=10)
    parser.add_argument("--policy", choices=POLICIES[1:], default="strict", help="Policy for the published figures")
    args = parser.parse_args()
    cutoff = pd.Timestamp(args.cutoff)

    cases = COMMON["load_cases"](args.cases_dir, args.reports_dir)
    forms = load_forms(args.reports_dir)
    ids = cases.assign(rid=cases.report_id.astype(str).str.split(", ")).explode("rid")
    forms = forms.merge(ids[["county", "rid"]].drop_duplicates().rename(columns={"rid": "report_id"}),
                        on=["county", "report_id"], how="inner")
    forms = forms.join(form_weights(forms, cutoff))

    # 1) Coverage: how much of each county's FY24-25 money sits on either side of the cutoff
    cov = forms.groupby(["county", "status"]).agg(forms=("report_id", "size"), dollars=("amt", "sum")).reset_index()
    cov["pct_dollars"] = cov.dollars / cov.groupby("county").dollars.transform("sum")

    # 2) Medians under each policy
    rows = []
    for policy in POLICIES:
        _, detail, _ = B03["summarize"](windowed_cases(cases, forms, policy), args.min_n)
        rows.append(detail.assign(policy=policy))
    long = pd.concat(rows, ignore_index=True)

    base = pd.read_csv(args.output.parent / "03b_cost_per_case_type_detail.csv")
    check = long[long.policy == "fy"].merge(base, on=["county", "charge_group"], suffixes=("", "_03b"))
    if not ((check.median_claimed_amount - check.median_claimed_amount_03b).abs().fillna(0) < 0.01).all():
        raise ValueError("'fy' policy does not reproduce 03b; check form/case reconciliation")

    wide = long.pivot_table(index=["county", "charge_group"], columns="policy",
                            values=["median_claimed_amount", "n_cases"], aggfunc="first")
    wide.columns = [f"{p}_{'median' if v.startswith('median') else 'n'}" for v, p in wide.columns]
    wide = wide.reset_index()
    for p in POLICIES[1:]:
        wide[f"{p}_pct_change"] = wide[f"{p}_median"] / wide["fy_median"] - 1
    wide["displayed_in_03b"] = wide.fy_n.ge(args.min_n)

    # 3) Published figures under the chosen policy, in 03b's layout
    display, detail, audit = B03["summarize"](windowed_cases(cases, forms, args.policy), args.min_n)
    columns = ["county", "analysis_case_id", "county_case_number", "report_id", "criminal_charge_code",
               "fy_claimed_amount", "window_share", "total_claimed_amount", "charge_group",
               "matched_groups", "included", "exclusion_reason"]
    name = lambda suffix: args.output.with_name(args.output.stem + suffix)
    COMMON["save"](display, args.output)
    COMMON["save"](detail.assign(policy=args.policy, cutoff=args.cutoff), name("_detail.csv"))
    COMMON["save"](audit[columns], name("_assignments.csv"))
    COMMON["save"](wide, name("_policies.csv"))
    COMMON["save"](cov, name("_coverage.csv"))


if __name__ == "__main__":
    main()
