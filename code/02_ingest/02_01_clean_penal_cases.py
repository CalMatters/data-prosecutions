"""Aggregate one county's claim rows and classify charges using a supplied lookup.

Requires pandas >= 2; Excel input additionally requires openpyxl.
Run --help for command-line usage, or call clean_cases(frame, lookup, county).
"""

import argparse
from collections import defaultdict
from pathlib import Path
import re
import warnings

import pandas as pd


RANK = {name: i for i, name in enumerate(
    ["Modifier", "Nonviolent Crime", "Institutional Crime", "Violent Crime"]
)}
TAGS = r"HSC|WIC|UIC|PC|HS|WI|VC"
NAMESPACE = {"HS": "HSC", "WI": "WIC"}
OCR_DIGITS = str.maketrans({"S": "5", "$": "5", "O": "0", "I": "1", "L": "1"})
FY_START, FY_END = pd.Timestamp("2024-07-01"), pd.Timestamp("2025-06-30")


def unique_join(values, separator=", "):
    return separator.join(dict.fromkeys(
        str(value).strip() for value in values
        if pd.notna(value) and str(value).strip()
    ))


def split_codes(value):
    if pd.isna(value):
        return []
    text = re.sub(r"\bAND\b", ";", str(value).upper())
    parts = []
    for segment in re.split(r"[;\n]+", text):
        segment = re.split(r"\s*[-\u2013\u2014]+\s*", segment, maxsplit=1)[0]
        # Recover adjacent citations separated only by a trailing code tag.
        segment = re.sub(rf"(?<=[\d)}}\]])({TAGS})(?=\s*\d)", r"\1;", segment)
        parts.extend(part.strip() for part in re.split(r"[,;/|]+", segment) if part.strip())
    return parts


def parse_code(token, *, strict=False):
    """Return namespace, full decimal section, and all readable subsections.

    Unknown text remains unresolved; do not guess a nearby statute number.
    """
    if re.search(r"\d\s+\d", token):
        return None  # A missing decimal/separator must not create a new statute.
    text = re.sub(r"\s+", "", token.upper()).lstrip("|_:§")
    text = re.sub(r"^(?:[({\[][A-Z]+[)}\]])+", "", text)
    prefix = re.match(rf"^({TAGS}):?", text)
    suffix = re.search(rf"\(?({TAGS})\)?$", text)
    tag = prefix[1] if prefix else suffix[1] if suffix else None
    if suffix:
        text = text[:suffix.start()]
    if prefix:
        text = text[prefix.end():]
    match = re.match(r"[0-9SOIL$]+(?:\.[0-9SOIL$]+)?", text)
    if not match or not re.search(r"\d", match[0]):
        return None
    section = re.sub(r"\.0+$", "", match[0].translate(OCR_DIGITS))
    tail = text[match.end():]
    if tail.startswith(".("):
        tail = tail[1:]
    # Accept a bare first letter (245a) or parenthesized subdivisions (245(a)(4)).
    if re.fullmatch(r"[A-Z]?(?:\([A-Z0-9]+\))*", tail):
        subsections = tuple(re.findall(r"[A-Z0-9]+", tail.lower(), flags=re.I))
    elif not strict and tail.startswith(("(", "{", "[")) and re.fullmatch(r"[A-Z0-9(){}\[\]\\]*", tail) and not re.search(r"\d{3,}", tail):
        subsections = None  # Only a unanimous section-level rating can resolve this.
    else:
        return None
    return NAMESPACE.get(tag, tag), section, subsections


def build_classifier(lookup):
    required = {"Penal Code Number", "Coarse Charge Ranking"}
    if not required.issubset(lookup.columns):
        raise ValueError(f"Lookup requires columns: {sorted(required)}")
    exact, families, namespaces = defaultdict(set), defaultdict(set), defaultdict(set)
    issues = []
    for index, row in lookup.dropna(subset=["Penal Code Number"]).iterrows():
        category = str(row["Coarse Charge Ranking"]).strip()
        if category not in {*RANK, "Unclassified"}:
            raise ValueError(f"Unknown lookup category at row {index}: {category}")
        tokens = split_codes(row["Penal Code Number"])
        # A combination's rating must not be assigned to its separate constituents.
        if category == "Violent Crime" and len(tokens) > 1:
            issues.append(f"Skipped compound violent entry: {row['Penal Code Number']}")
            continue
        for token in tokens:
            parsed = parse_code(token, strict=True)
            if parsed is None:
                issues.append(f"Unreadable lookup entry: {token}")
                continue
            namespace, section, subs = parsed
            namespace = namespace or ("HSC" if section.startswith("113") else "PC")
            exact[(namespace, section, subs)].add(category)
            families[(namespace, section)].add(category)
            namespaces[section].add(namespace)
    for key, categories in exact.items():
        if len(categories) > 1:
            issues.append(f"Conflicting exact lookup entry: {key}: {sorted(categories)}")
    if issues:
        warnings.warn("Lookup review:\n" + "\n".join(issues), stacklevel=2)

    def classify(values):
        cleaned, matched, underlying, modifiers, categories = set(), set(), set(), set(), set()
        unknown = []
        for value in values:
            tokens = split_codes(value)
            if not tokens:
                unknown.append("[missing charge]")
            for token in tokens:
                parsed = parse_code(token)
                if parsed is None:
                    unknown.append(token)
                    continue
                namespace, section, subs = parsed
                if namespace is None:
                    options = namespaces.get(section, {"PC"})
                    if len(options) != 1:
                        unknown.append(token)
                        continue
                    namespace = next(iter(options))
                code = f"{namespace} {section}" + "".join(f"({sub})" for sub in (subs or ()))
                cleaned.add(code)
                # Prefer full subdivisions. Only use a section-wide fallback when
                # every lookup entry for that exact decimal section agrees.
                cats = exact.get((namespace, section, subs))
                if cats is None:
                    cats = families.get((namespace, section), set())
                if len(cats) != 1 or "Unclassified" in cats:
                    unknown.append(token)
                    continue
                category = next(iter(cats))
                matched.add(code)
                if category == "Modifier":
                    modifiers.add(code)
                else:
                    underlying.add(code)
                    categories.add(category)
        known_max = max(categories, key=RANK.get) if categories else pd.NA
        # A partial low-severity match is not a confirmed case maximum.
        maximum = known_max if categories and (not unknown or known_max == "Violent Crime") else pd.NA
        return {
            "criminal_charge_code": ", ".join(sorted(cleaned)),
            "recognized_charge_families": ", ".join(sorted(matched)),
            "underlying_charge_codes": ", ".join(sorted(underlying)),
            "modifier_codes": ", ".join(sorted(modifiers)),
            "max_severity": maximum,
            "known_substantive_max_severity": known_max,
            "charge_severities": ", ".join(sorted(categories, key=RANK.get, reverse=True)),
            "n_unique_charges": len(underlying),
            "unmatched_charge_codes": unique_join(unknown, "; "),
            "charge_review_required": bool(unknown) or not categories,
        }
    return classify


def claim_periods(frame):
    """Use billing month/year first, otherwise explicit claim start/end dates."""
    empty = pd.Series(pd.NaT, index=frame.index, dtype="datetime64[ns]")
    month = empty.copy()
    if {"year", "month"}.issubset(frame.columns):
        month = pd.to_datetime({
            "year": pd.to_numeric(frame["year"], errors="coerce").to_numpy(dtype=float, na_value=float("nan")),
            "month": pd.to_numeric(frame["month"], errors="coerce").to_numpy(dtype=float, na_value=float("nan")), "day": 1,
        }, errors="coerce")
        month.index = frame.index
    start, end = empty.copy(), empty.copy()
    if "start_date" in frame:
        start = pd.to_datetime(frame["start_date"], format="mixed", errors="coerce")
    if "end_date" in frame:
        end = pd.to_datetime(frame["end_date"], format="mixed", errors="coerce")
    # Both boundaries are required when there is no valid billing month.
    return month.combine_first(start), (month + pd.offsets.MonthEnd(0)).combine_first(end)


def clean_cases(frame, lookup, county=None, *, keep_investigation=False):
    """Return (all_period_cases, FY2425_cases); never modify the input frame.

    FY output is regrouped from claims wholly within FY, not lifetime case sums.
    Missing dates and boundary-straddling claims stay in all-period output only.
    """
    x = frame.copy().reset_index(drop=True)
    x.columns = x.columns.str.strip()
    required = {"county_case_number", "criminal_charge_code", "total_claimed_amount"}
    if not required.issubset(x):
        raise ValueError(f"Input requires columns: {sorted(required)}")
    counties = x.get("county", pd.Series(dtype="string")).dropna().astype(str).str.strip()
    names = {name.casefold() for name in counties if name}
    if len(names) > 1 or (county and names and names != {county.strip().casefold()}):
        raise ValueError("Supply one county per input; --county must agree with its county column.")
    county = county or next((name for name in counties if name), None)
    if not county:
        raise ValueError("Provide --county or a populated county column.")
    x["county"] = county.strip()
    if "report_id" not in x:
        x["report_id"] = [f"source_row_{i + 1}" for i in x.index]
    ids = x["report_id"].dropna().astype(str).str.strip()
    if ids[ids.ne("")].duplicated().any():
        raise ValueError("Duplicate report_id values: resolve duplicate claims before summing.")
    for col in ["subject_name", "case_status"]:
        if col not in x:
            x[col] = pd.NA
    hours = [col for col in x if col.lower().endswith(" hours") or col == "da_hours"]
    for col in ["total_claimed_amount", *hours]:
        text = x[col].astype("string").str.strip().replace("", pd.NA)
        text = text.str.replace(r"[$,]", "", regex=True).str.replace(r"^\((.*)\)$", r"-\1", regex=True)
        x[col] = pd.to_numeric(text, errors="raise")
    x["_start"], x["_end"] = claim_periods(x)
    x["date_review_required"] = x["_start"].isna() | x["_end"].isna() | x["_end"].lt(x["_start"])
    x["county_case_number"] = x["county_case_number"].astype("string").str.strip().replace("", pd.NA)
    x["generated_case_id"] = x["county_case_number"].isna()
    x["_group"] = [
        ("missing", i) if pd.isna(case) else ("case", case)
        for i, case in zip(x.index, x["county_case_number"])
    ]
    if not keep_investigation:
        mask = x["criminal_charge_code"].astype("string").str.fullmatch(
            r"\s*UNDER INVESTIGATION\s*[.!]?\s*", case=False, na=False)
        x = x.loc[~mask].copy()
    classify = build_classifier(lookup)

    def aggregate(claims):
        rows = []
        for key, g in claims.groupby("_group", sort=False):
            start, end = g["_start"].min(), g["_end"].max()
            statuses = list(dict.fromkeys(g["case_status"].dropna().astype(str).str.strip()))
            completed = [s for s in statuses if s and s.casefold() != "in process"]
            row = {
                "county": county.strip(),
                "county_case_number": g["county_case_number"].iloc[0],
                "case_id": f"generated_id_row_{key[1] + 1}" if key[0] == "missing" else f"case:{key[1]}",
                "generated_case_id": bool(g["generated_case_id"].any()),
                "report_id": unique_join(g["report_id"]), "n_reports": len(g),
                "subject_name": unique_join(g["subject_name"]),
                "total_claimed_amount": g["total_claimed_amount"].sum(min_count=1),
                **{col: g[col].sum(min_count=1) for col in hours},
                "criminal_charge_code_raw": unique_join(g["criminal_charge_code"]),
                "case_status": unique_join(completed or statuses, " | "),
                "start_date": start, "end_date": end,
                "date_range": f"{start.month}/{start.year} - {end.month}/{end.year}" if pd.notna(start) and pd.notna(end) else pd.NA,
                "date_review_required": bool(g["date_review_required"].any()),
                "subject_name_conflict": g["subject_name"].dropna().nunique() > 1,
                **classify(g["criminal_charge_code"]),
            }
            rows.append(row)
        return pd.DataFrame(rows)

    all_cases = aggregate(x)
    in_fy = ~x["date_review_required"] & x["_start"].ge(FY_START) & x["_end"].le(FY_END)
    uncertain = x["date_review_required"] | (
        x["_start"].le(FY_END) & x["_end"].ge(FY_START) & ~in_fy)
    if uncertain.any():
        warnings.warn(f"{uncertain.sum()} claims have missing/invalid dates or cross an FY boundary; excluded from FY output.", stacklevel=2)
    fy_cases = aggregate(x.loc[in_fy]).reindex(columns=all_cases.columns)
    return all_cases, fy_cases


def read_table(path, sheet=0):
    path = Path(path)
    if path.suffix.lower() in {".xlsx", ".xlsm"}:
        return pd.read_excel(path, sheet_name=sheet, dtype="string")
    if path.suffix.lower() == ".csv":
        return pd.read_csv(path, dtype="string")
    raise ValueError("Input and lookup must be CSV or XLSX files.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("lookup", type=Path)
    parser.add_argument("--county", help="Inferred from input county column if omitted.")
    parser.add_argument("--sheet", default=0, help="Input Excel sheet name; defaults to first sheet.")
    parser.add_argument("--lookup-sheet", default=0)
    parser.add_argument("--output-dir", type=Path, default=Path("cleaned_cases"))
    parser.add_argument("--keep-investigation", action="store_true")
    args = parser.parse_args()
    all_cases, fy_cases = clean_cases(
        read_table(args.input, args.sheet), read_table(args.lookup, args.lookup_sheet),
        args.county, keep_investigation=args.keep_investigation)
    if all_cases.empty:
        raise ValueError("No eligible claim rows remain; no output files written.")
    slug = re.sub(r"[^a-z0-9]+", "_", all_cases["county"].iloc[0].lower()).strip("_")
    if not slug:
        raise ValueError("County name must contain at least one letter or digit.")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for suffix, result in [("all", all_cases), ("2425", fy_cases)]:
        path = args.output_dir / f"{slug}_penalcases_{suffix}.csv"
        result.to_csv(path, index=False, date_format="%Y-%m-%d")
        print(f"{path}: {len(result)} cases; {int(result['charge_review_required'].sum())} require charge review")


if __name__ == "__main__":
    main()
