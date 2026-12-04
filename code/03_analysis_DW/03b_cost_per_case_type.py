"""Median claimed dollars by county and five pooled offense groups.

Replicates the project's 'penal code mapping' presentation scheme, not a fresh
legal classification. Each case enters its highest-priority matching group once.
Enhancements/attempt (e.g. 664) alone do not establish the underlying offense.
Uses FY24-25 cases built only from forms entirely within the FY (not the WBC
files used by 03a), so medians reflect FY24-25 costs alone.
Declined referrals are dropped for every county (apples to apples): medians use
only cases the DA prosecuted, excluding Amador's "prosecution declined" cases
and San Diego's "Rejected" referrals.
"""
from pathlib import Path
import re
import runpy

import pandas as pd

COMMON = runpy.run_path(str(Path(__file__).with_name("01a_charges_pp.py")))
GROUPS = ["Low-level non-assault", "Prison drugs/contraband", "Weapon possession",
          "Battery, including gassing", "Aggravated assault / serious or violent felonies"]
PATTERN = re.compile(
    r"(?<![A-Z0-9.])(?:(HSC|WIC|UIC|PC|HS|WI|VC)\s*:?\s*)?"
    r"(\d+(?:\.\d+)?)(\s*(?:\([A-Z0-9]+\)\s*)*)([A-Z](?![A-Z]))?"
    r"(?:\s*(HSC|WIC|UIC|PC|HS|WI|VC)\b)?"
)


def parse_codes(value):
    if pd.isna(value):
        return set()
    text = re.sub(r"\bAND\b", ";", str(value).upper().replace("\u00a9", "(C)"))
    text = re.sub(r"\(\s*([A-Z0-9]+)\s*\)", r"(\1)", text)
    tokens = set()
    for prefix, section, subs, suffix, trailing in PATTERN.findall(text):
        tag = prefix or trailing or ""
        tag = {"HS": "HSC", "WI": "WIC"}.get(tag, tag)
        section = re.sub(r"\.0+$", "", section)
        subsection = re.sub(r"[()\s]", "", subs).lower() or suffix.lower()
        tokens.add((tag, section, subsection))
    return tokens


def find_charge_groups(value):
    tokens = parse_codes(value)
    pc = {(s, u) for tag, s, u in tokens if tag in {"", "PC"}}
    roots = {s for s, _ in pc}
    # These explicit rules reproduce the prior analytical scheme. Wobblers and
    # broad roots are assumptions, not confirmation of a statutory strike.
    serious = bool(roots & {"187", "4500", "203", "211", "209", "220",
                            "261", "244", "422", "136.1", "451"})
    serious |= any(
        (s == "192" and u == "a")
        or (s in {"286", "287"} and u.startswith(("c", "d")))
        or (s == "288" and u.startswith(("a", "b")))
        or (s == "289" and u.startswith(("a", "j")))
        for s, u in pc
    )
    simple_drugs = any(tag in {"", "PC", "HSC"} and s in {"11350", "11377", "11364"}
                       for tag, s, _ in tokens)
    gassing_wic = any(tag in {"", "PC", "WIC"} and s == "1768.85" for tag, s, _ in tokens)
    matches = [
        bool(roots & {"314", "314.1", "4570", "4576"}) or simple_drugs
        or any(s == "647" and u.startswith("j") for s, u in pc),
        any(s == "4573" or s.startswith("4573.") for s in roots),
        "4502" in roots,
        bool(roots & {"4501.5", "242", "243", "243.1", "4501.1", "243.9"}) or gassing_wic,
        bool(roots & {"4501", "245"}) or serious,
    ]
    return [group for group, matched in zip(GROUPS, matches) if matched]


# DECLINED REFERRALS (revised 2026-12-04): drop Amador "prosecution declined" and
# San Diego "Reject"/"Rejected" cases from the medians, so medians reflect only
# cases where prosecution went forward. True drops both together (not one county
# without the other); False keeps both.
# 03a/03c and case counts follow 01a_charges_pp.py instead (Amador declined dropped).
EXCLUDE_DECLINED_REFERRALS = True


def summarize(cases, minimum=10):
    if minimum < 1:
        raise ValueError("Minimum sample size must be positive")
    audit = cases.copy()
    matches = audit.criminal_charge_code.map(find_charge_groups)
    audit["charge_group"] = matches.map(lambda groups: groups[-1] if groups else pd.NA)
    audit["matched_groups"] = matches.map(lambda groups: " | ".join(groups))
    audit["multiple_charge_groups"] = matches.str.len().gt(1)
    declined = pd.Series(False, index=audit.index)
    if EXCLUDE_DECLINED_REFERRALS:
        declined = COMMON["prosecution_declined"](audit) | COMMON["san_diego_rejected"](audit)
    audit["included"] = ~audit.administrative_record & ~declined & audit.charge_group.notna()
    audit["exclusion_reason"] = ""
    audit.loc[audit.charge_group.isna(), "exclusion_reason"] = "No matching offense group"
    audit.loc[audit.administrative_record, "exclusion_reason"] = "Administrative form, not an individual case"
    audit.loc[declined, "exclusion_reason"] = "Prosecution declined (Amador)"
    audit.loc[declined & audit.county.eq("San Diego"), "exclusion_reason"] = "Referral rejected (San Diego)"
    grid = pd.MultiIndex.from_product([COMMON["COUNTIES"], GROUPS], names=["county", "charge_group"])
    detail = audit.loc[audit.included].groupby(["county", "charge_group"]).agg(
        n_cases=("analysis_case_id", "size"), n_with_value=("total_claimed_amount", "count"),
        median_claimed_amount=("total_claimed_amount", "median")
    ).reindex(grid).reset_index()
    for col in ["n_cases", "n_with_value"]:
        detail[col] = detail[col].fillna(0).astype(int)
    detail["suppressed"] = detail.n_with_value.lt(minimum)
    detail["display_value"] = detail.median_claimed_amount.where(~detail.suppressed)
    wide = detail.pivot(index="charge_group", columns="county", values="display_value")
    wide = wide.reindex(index=GROUPS, columns=COMMON["COUNTIES"])
    wide.columns.name = None
    return wide.reset_index(), detail, audit


def main():
    parser = COMMON["arguments"](__doc__, "03b_cost_per_case_type.csv")
    parser.add_argument("--min-n", type=int, default=10, help="Minimum nonmissing amounts per county/group")
    args = parser.parse_args()
    cases = COMMON["load_cases"](args.cases_dir, args.reports_dir)
    wide, detail, audit = summarize(cases, args.min_n)
    COMMON["save"](wide, args.output)
    COMMON["save"](detail, args.output.with_name(args.output.stem + "_detail.csv"))
    columns = ["county", "analysis_case_id", "county_case_number", "report_id", "case_status", "criminal_charge_code",
               "total_claimed_amount", "charge_group", "matched_groups", "multiple_charge_groups",
               "included", "exclusion_reason"]
    COMMON["save"](audit[columns], args.output.with_name(args.output.stem + "_assignments.csv"))
    print(audit.groupby("county").included.agg(["sum", "size"]).to_string())


if __name__ == "__main__":
    main()
