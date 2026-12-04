"""Aggregate one county's claim rows and classify charges using a supplied lookup.

Requires pandas >= 2; Excel input additionally requires openpyxl.
Run --help for command-line usage, or call clean_cases(frame, lookup, county).
"""

import argparse
from collections import defaultdict
from pathlib import Path
import re
import warnings
from difflib import SequenceMatcher

import pandas as pd


RANK = {name: i for i, name in enumerate(
    ["Modifier", "Nonviolent Crime", "Institutional Crime", "Violent Crime"]
)}
TAGS = r"HSC|WIC|UIC|PC|HS|WI|VC"
NAMESPACE = {"HS": "HSC", "WI": "WIC"}
OCR_DIGITS = str.maketrans({"S": "5", "$": "5", "O": "0", "I": "1", "L": "1"})
FY_START, FY_END = pd.Timestamp("2024-07-01"), pd.Timestamp("2025-06-30")


# ---------------------------------------------------------------------------
# AMADOR/MADERA COUNTY CASE NUMBER NORMALIZATION (added 2026-11-24)
# Repairs OCR misreads of county case numbers before duplicate detection and
# grouping, so forms for one case are not split across garbled IDs. Vetted
# against source PDFs: 147 of 153 flagged FY24-25 entries resolve correctly.
# Applies to Amador and Madera only (NORMALIZED_CASE_NUMBER_COUNTIES).
#   0. Strip a parenthesis and all text after it (added 2026-11-29), e.g.
#      "230R33158\r\n(05)" -> "230R33158", "25CR35131\r\n(05) NAME" ->
#      "25CR35131". Values that begin with "(" (field labels) are left as-is.
#   1. Swap OCR symbols for digits: "§" -> "5", "$" -> "1". IDs matching
#      neither pattern below receive only the "§" swap (e.g. Madera "§915-21").
#   2. YYCR#####: keep the first two digits and last five digits; whatever
#      sits between them (0R, C0R, GR, 8CR, ...) becomes "CR". A stray leading
#      letter and a sixth trailing digit are dropped.
#   3. YYMH#####: drop stray letters around "MH" and zero-pad to five digits.
#   4. Years after 25 are misreads: CR numbers >= 34500 become 25, lower
#      numbers become 23; MH numbers become 25.
#   Amador and Madera (added 2026-11-29; PUNCTUATION_CLEANED_COUNTIES):
#   5. OCR read "C" as "\u20ac": "24\u20acR33471" -> "24CR33471".
#   6. Punctuation does not block the YYCR/YYMH match ("23CR33044." -> "23CR33044").
#   7. Other IDs take the "\u00a7" swap, then keep only letters, digits and "-"
#      (whitespace removed): "RIMS# 24-99" and "RIMS #24-99" -> "RIMS24-99";
#      "IR #114802" -> "IR114802"; "C R 3 3 1 8 5" -> "CR33185".
# ---------------------------------------------------------------------------
CASE_NUMBER_CR = re.compile(r"[A-Z]?(\d\d)[A-Z0-9]{0,3}?R(\d{5})\d?")
CASE_NUMBER_MH = re.compile(r"[A-Z]?(\d\d)[A-Z0-9]{0,2}?MH[A-Z]?0*(\d{3,5})")
LATEST_CASE_YEAR, FIRST_2025_CR_NUMBER = 25, 34500
NORMALIZED_CASE_NUMBER_COUNTIES = {"amador", "madera"}
PUNCTUATION_CLEANED_COUNTIES = {"amador", "madera"}


def normalize_county_case_number(value, clean_punctuation=False):
    """Return the repaired case number; unmatched IDs receive only the "§" swap
    (or, with clean_punctuation, rules 5-7)."""
    if pd.isna(value):
        return value
    raw = str(value)
    # Rule 0: drop a trailing parenthetical and everything after it (OCR picks
    # up the next field label, e.g. "24CR33651\r\n(05) NAME" -> "24CR33651").
    head = raw.split("(", 1)[0].strip()
    if head:
        value = raw = head
    if clean_punctuation:
        raw = raw.replace("\u20ac", "C")
    lines = raw.splitlines() or [""]
    text = lines[0].upper().replace(" ", "")
    text = text.replace("\u00a7", "5").replace("$", "1")
    if clean_punctuation:
        text = re.sub(r"[^A-Z0-9]", "", text)
    match = CASE_NUMBER_MH.fullmatch(text)
    if match:
        year = min(int(match[1]), LATEST_CASE_YEAR)
        return f"{year:02d}MH{int(match[2]):05d}"
    match = CASE_NUMBER_CR.fullmatch(text)
    if match:
        year, number = int(match[1]), match[2]
        if year > LATEST_CASE_YEAR:
            year = 25 if int(number) >= FIRST_2025_CR_NUMBER else 23
        return f"{year:02d}CR{number}"
    if clean_punctuation:
        return re.sub(r"[^A-Za-z0-9-]", "", raw.replace("\u00a7", "5")) or pd.NA
    if "\u00a7" in raw:
        return raw.replace("\u00a7", "5")
    return value


# CR serials reviewed 2026-11-30 and deliberately left under two case numbers
# (outside FY24-25, or no OCR misread found); not re-flagged on each run.
REVIEWED_CR_SERIAL_CONFLICTS = {"amador": {"15403", "33626", "33782"}}


def cr_serial_conflicts(cases):
    """Grouped YYCR##### cases whose five-digit serial appears under another year.

    CR serials rise with each new case, so one serial should map to one case
    number; a shared serial usually means OCR misread the year (e.g. 24CR30351
    for 21CR30351). Flag only: fix confirmed misreads in the manual fix table.
    """
    numbers = cases["county_case_number"].astype("string").str.strip()
    serial = numbers.str.extract(r"^\d\dCR(\d{5})$", expand=False)
    shared = serial.notna() & serial.map(serial.value_counts()).gt(1).fillna(False).astype(bool)
    columns = [c for c in ["county_case_number", "subject_name", "subject_cdcr_number", "report_id",
                           "n_reports", "total_claimed_amount", "date_range"] if c in cases]
    result = cases.loc[shared, columns].copy()
    result.insert(0, "cr_serial", serial[shared])
    return result.sort_values(["cr_serial", "county_case_number"]).reset_index(drop=True)
# ----------------------- END AMADOR/MADERA NORMALIZATION ---------------------------


# MONTEREY CASE NUMBER PREFIX (added 2026-12-04) ------------------------------
# From May 2025 Monterey prints county case numbers as "053-######"; forms
# through Apr 2025 print the bare six digits. Strip the prefix so the forms
# group under one case: 233 of the 389 May-Jun 2025 numbers match an FY24-25
# number once stripped, 203 of those with an identical charge string.
MONTEREY_CASE_PREFIX = re.compile(r"^\s*053-(\d{6})\s*$")


def normalize_monterey_case_number(value):
    if pd.isna(value):
        return value
    match = MONTEREY_CASE_PREFIX.fullmatch(str(value))
    return match[1] if match else value
# ----------------------- END MONTEREY CASE NUMBER PREFIX ---------------------


# AMADOR CASE STATUS DATE REPAIR (added 2026-11-30) ---------------------------
# Repairs OCR misreads in the leading m/d/yyyy date of a case status, before
# grouping, so a resolved case keeps a usable resolution date. Checked against
# billing months: every repaired FY24-25 date falls in or before its form's month.
#   1. "§" and "$" are a misread "5": "§/16/2025" -> "5/16/2025", "7/$/2024" -> "7/5/2024".
#   2. A slash misread as "1" (date has one slash, not two): "4/412025" ->
#      "4/4/2025", "4/512024" -> "4/5/2024", "4111/2025" -> "4/11/2025".
# Anything else is left as-is (e.g. "8/0/2024", "131/2025", "413/24").
STATUS_DATE_COUNTIES = {"amador"}
STATUS_DATE = re.compile(r"^[\d§$/]+")
MISSING_DAY_SLASH = re.compile(r"(\d{1,2})/(\d{1,2})1(\d{4})")
MISSING_MONTH_SLASH = re.compile(r"(\d)1(\d{1,2})/(\d{4})")


def repair_status_date(value):
    """Return the status with OCR misreads fixed in its leading date."""
    if pd.isna(value):
        return value
    text = str(value)
    match = STATUS_DATE.match(text)
    if not match:
        return value
    date = match[0].replace("§", "5").replace("$", "5")
    for pattern in (MISSING_DAY_SLASH, MISSING_MONTH_SLASH):
        if pattern.fullmatch(date):
            date = pattern.sub(r"\1/\2/\3", date)
            break
    return date + text[match.end():]
# ----------------------- END AMADOR CASE STATUS DATE REPAIR ------------------------


# AMADOR FORM 1B RECONCILIATION (added 2026-11-29) ----------------------------
# Amador files one claim batch (source PDF) per billing month; the batch's
# Form 1B total is the amount certified for that month. Two rules make the
# Form 1A pages sum to those totals:
#   1. Every form takes its batch's billing month: the month most of the
#      batch's forms state. Fills undated forms and overrides OCR month misreads.
#   2. Within a batch, a later form repeating an earlier form's subject name,
#      case number and amount is a reprinted page and is dropped.
BATCH_RULE_COUNTIES = {"amador"}


def assign_batch_billing_month(frame):
    """Set month/year on every form to the most common billing month of its source_file."""
    period = (pd.to_numeric(frame["year"], errors="coerce") * 100
              + pd.to_numeric(frame["month"], errors="coerce"))
    batch = period.groupby(frame["source_file"]).agg(
        lambda s: s.mode().iloc[0] if s.notna().any() else float("nan"))
    period = frame["source_file"].map(batch)
    frame["year"], frame["month"] = period // 100, period % 100
    return frame


def same_batch_duplicate_mask(frame):
    """Later forms repeating an earlier form's batch, subject name, case number and amount."""
    keys = pd.DataFrame({
        "batch": frame["source_file"],
        "name": (frame["subject_name"].astype("string").str.upper()
                 .str.replace(r"[^A-Z]", "", regex=True).replace("", pd.NA)),
        "case": frame["county_case_number"].astype("string").str.strip().replace("", pd.NA),
        "amount": frame["total_claimed_amount"].round(2),
    })
    return keys.notna().all(axis=1) & keys.duplicated(keep="first")
# ----------------------- END AMADOR FORM 1B RECONCILIATION -------------------------


# Manual case number fixes live in each county's step-02 script; read the
# literal table without executing that script (it imports this module).
AMADOR_MANUAL_FIXES_PATH = Path(__file__).with_name("02_02_clean_penal_cases_Amador.py")
MANUAL_FIXES_PATHS = {
    "amador": AMADOR_MANUAL_FIXES_PATH,
    "san diego": Path(__file__).with_name("02_02_clean_penal_cases_SanDiego.py"),
}


def amador_manual_case_fixes(path=AMADOR_MANUAL_FIXES_PATH):
    """Return {report_id: {column: value}} from MANUAL_CASE_NUMBER_FIXES, or {}."""
    import ast
    if not Path(path).exists():
        return {}
    for node in ast.parse(Path(path).read_text()).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "MANUAL_CASE_NUMBER_FIXES" for t in node.targets):
            return ast.literal_eval(node.value)
    return {}


def apply_manual_case_fixes(frame, fixes):
    """Overwrite listed columns for listed report_ids; every report_id must exist."""
    if not fixes:
        return frame
    ids = frame["report_id"].astype(str).str.strip()
    missing = sorted(set(fixes) - set(ids))
    if missing:
        warnings.warn(f"Manual case fixes not found in claims: {missing}", stacklevel=2)
    for report_id, values in fixes.items():
        rows = ids.eq(report_id)
        if not rows.any():
            continue
        for column, value in values.items():
            if column not in frame:
                raise ValueError(f"Manual fix column not in claims: {column}")
            frame.loc[rows, column] = value
    return frame


# ---------------------------------------------------------------------------
# SAN DIEGO CASE GROUPING (added 2026-12-04, SCO copies with unredacted numbers)
# A San Diego case number pairs a DA case number (three letters + three digits,
# e.g. BCK789) with a court number (e.g. CS325406 / SCS325406), in either order
# and with varying "/" spacing, so one case's forms arrive under several strings.
# Forms are one case when they share the same number string (whitespace
# ignored), a DA case number, or a court number (a "C" court prefix is read as
# "SC": CS325406 = SCS325406). As with exact strings, co-defendants on one DA
# case (or one seven-digit referral number, e.g. 1729242) form one case row.
# Source entry errors are corrected first (MANUAL_CASE_NUMBER_FIXES in
# 02_02_clean_penal_cases_SanDiego.py), e.g. a form carrying another
# defendant's court number.
# ---------------------------------------------------------------------------
CASE_GROUPING_COUNTIES = {"san diego"}
SAN_DIEGO_DA_NUMBER = re.compile(r"[A-Z]{3}\d{3}")
SAN_DIEGO_COURT_NUMBER = re.compile(r"S?C[A-Z]\d{6}")


def san_diego_case_groups(numbers):
    """Return one group label per form (the group's first number); missing stays NA."""
    parent = {}

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    first = {}
    for i, number in enumerate(numbers):
        if pd.isna(number):
            continue
        parent[i] = i
        compact = re.sub(r"\s+", "", str(number)).upper()
        keys = [("string", compact)]
        for part in compact.split("/"):
            if SAN_DIEGO_DA_NUMBER.fullmatch(part):
                keys.append(("da", part))
            elif SAN_DIEGO_COURT_NUMBER.fullmatch(part):
                keys.append(("court", part if part.startswith("S") else "S" + part))
        for key in keys:
            if key in first:
                parent[find(i)] = find(first[key])
            else:
                first[key] = i
    return [pd.NA if i not in parent else numbers[find(i)] for i in range(len(numbers))]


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
        investigation = False
        for value in values:
            tokens = split_codes(value)
            if not tokens:
                unknown.append("[missing charge]")
            for token in tokens:
                if re.fullmatch(r"UNDER\s+INVESTIGATION[.!]?", token, re.I):
                    investigation = True
                    continue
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
        # Investigation is a status, not an additional unknown offense, when
        # another substantive charge in this grouped case is recognized.
        if categories:
            unknown = [token for token in unknown if not re.match(r"^UNDER\s+INVESTIGATION\b", token, re.I)]
        known_max = max(categories, key=RANK.get) if categories else pd.NA
        # A partial low-severity match is not a confirmed case maximum.
        maximum = known_max if categories and (not unknown or known_max == "Violent Crime") else pd.NA
        # A status-only case still incurred costs. It is resolved as Other,
        # without hiding genuinely unknown charges alongside the status.
        if investigation and not categories and not unknown:
            maximum = "Other"
        return {
            "criminal_charge_code": ", ".join(sorted(cleaned)),
            "recognized_charge_families": ", ".join(sorted(matched)),
            "underlying_charge_codes": ", ".join(sorted(underlying)),
            "modifier_codes": ", ".join(sorted(modifiers)),
            "max_severity": maximum,
            "known_substantive_max_severity": known_max,
            "charge_severities": ", ".join(sorted(categories, key=RANK.get, reverse=True)) if categories else ("Other" if investigation and not unknown else ""),
            "n_unique_charges": len(underlying),
            "unmatched_charge_codes": unique_join(unknown, "; "),
            "charge_review_required": bool(unknown) and known_max != "Violent Crime" if categories else bool(unknown),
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


def duplicate_claim_mask(frame):
    """Later forms with the same CDCR, case number, exact amount, and cost dates.

    Incomplete keys never match. Normalize identifier case/whitespace and Excel
    integer suffixes, but retain punctuation to avoid conflating distinct IDs.
    Cost dates are the period from claim_periods (billing month, otherwise the
    form's start/end dates); forms with missing dates are never duplicates.
    Identical amounts in different periods are separate reimbursements.
    """
    columns = ["subject_cdcr_number", "county_case_number", "total_claimed_amount"]
    if not set(columns).issubset(frame):
        return pd.Series(False, index=frame.index)
    keys = frame[columns].copy()
    for col in columns[:2]:
        keys[col] = (keys[col].astype("string").str.upper()
                     .str.replace(r"\s+", "", regex=True)
                     .str.replace(r"^(\d+)\.0+$", r"\1", regex=True)
                     .replace(["", "NAN", "<NA>", "NONE", "NULL", "N/A", "NA", "UNKNOWN", "REDACTED", "[REDACTED]"], pd.NA))
    # DATE MATCHING: a duplicate must also repeat the dates when costs were incurred.
    keys["_start"], keys["_end"] = claim_periods(frame)
    complete = keys.notna().all(axis=1)
    return complete & keys.duplicated(keep="first")


def clean_cases(frame, lookup, county=None, *, keep_investigation=True, include_diagnostics=False, include_boundary_crossing=False):
    """Return (all_period_cases, FY2425_cases); never modify the input frame.

    FY output is regrouped from forms entirely within FY, not lifetime case sums.
    Opt into boundary-crossing forms with include_boundary_crossing=True (WBC).
    Included amounts are never prorated or dates clipped. All-period scope is unchanged.
    Missing/invalid dates stay in all-period output only.
    Duplicate complete CDCR/case/amount keys keep the first source form before
    FY selection. Investigation-only forms are retained by default.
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
    for col in ["subject_name", "case_status"]:
        if col not in x:
            x[col] = pd.NA
    hours = [col for col in x if col.lower().endswith(" hours") or col == "da_hours"]
    for col in ["total_claimed_amount", *hours]:
        text = x[col].astype("string").str.strip().replace("", pd.NA)
        text = text.str.replace(r"[$,]", "", regex=True).str.replace(r"^\((.*)\)$", r"-\1", regex=True)
        x[col] = pd.to_numeric(text, errors="raise")
    # MANUAL CASE NUMBER FIXES (tables in 02_02_clean_penal_cases_<County>.py).
    if county.strip().casefold() in MANUAL_FIXES_PATHS:
        x = apply_manual_case_fixes(x, amador_manual_case_fixes(MANUAL_FIXES_PATHS[county.strip().casefold()]))
    # AMADOR/MADERA CASE NUMBER NORMALIZATION: must run before duplicate detection.
    if county.strip().casefold() in NORMALIZED_CASE_NUMBER_COUNTIES:
        clean_punctuation = county.strip().casefold() in PUNCTUATION_CLEANED_COUNTIES
        x["county_case_number"] = x["county_case_number"].map(
            lambda value: normalize_county_case_number(value, clean_punctuation))
    if county.strip().casefold() == "monterey":
        x["county_case_number"] = x["county_case_number"].map(normalize_monterey_case_number)
    # AMADOR CASE STATUS DATE REPAIR: before grouping so repaired statuses dedupe.
    if county.strip().casefold() in STATUS_DATE_COUNTIES:
        x["case_status"] = x["case_status"].map(repair_status_date)
    # AMADOR FORM 1B RECONCILIATION: batch billing month, then drop reprinted pages.
    if county.strip().casefold() in BATCH_RULE_COUNTIES and "source_file" in x:
        x = assign_batch_billing_month(x)
        repeats = same_batch_duplicate_mask(x)
        if repeats.any():
            warnings.warn(f"Dropped {repeats.sum()} repeated forms by batch/name/case/amount (keeping first).", stacklevel=2)
            x = x.loc[~repeats].copy()
    duplicates = duplicate_claim_mask(x)
    if duplicates.any():
        warnings.warn(f"Dropped {duplicates.sum()} duplicate claims by CDCR/case/amount/dates (keeping first).", stacklevel=2)
        x = x.loc[~duplicates].copy()
    ids = x["report_id"].dropna().astype(str).str.strip()
    if ids[ids.ne("")].duplicated().any():
        raise ValueError("Duplicate report_id values: resolve duplicate claims before summing.")
    x["_start"], x["_end"] = claim_periods(x)
    x["date_review_required"] = x["_start"].isna() | x["_end"].isna() | x["_end"].lt(x["_start"])
    x["county_case_number"] = x["county_case_number"].astype("string").str.strip().replace("", pd.NA)
    x["generated_case_id"] = x["county_case_number"].isna()
    case_key = x["county_case_number"]
    # SAN DIEGO CASE GROUPING: shared DA or court number (see above).
    if county.strip().casefold() in CASE_GROUPING_COUNTIES:
        case_key = pd.Series(san_diego_case_groups(list(x["county_case_number"])), index=x.index)
    x["_group"] = [
        ("missing", i) if pd.isna(case) else ("case", case)
        for i, case in zip(x.index, case_key)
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
    # Select forms before grouping so one crossing form cannot exclude a whole case.
    overlaps = ~x["date_review_required"] & x["_start"].le(FY_END) & x["_end"].ge(FY_START)
    crossing = overlaps & (x["_start"].lt(FY_START) | x["_end"].gt(FY_END))
    if crossing.any():
        action = "Included (WBC)" if include_boundary_crossing else "Excluded"
        amount = x.loc[crossing, "total_claimed_amount"].sum(min_count=1)
        warnings.warn(f"{action} {crossing.sum()} boundary-crossing forms totaling ${amount:,.2f}; "
                      "this is their full claimed amount, not an estimate of out-of-FY costs.", stacklevel=2)
    in_fy = overlaps if include_boundary_crossing else overlaps & ~crossing
    uncertain = x["date_review_required"]
    if uncertain.any():
        warnings.warn(f"{uncertain.sum()} claims have missing/invalid dates; excluded from FY output.", stacklevel=2)
    fy_cases = aggregate(x.loc[in_fy]).reindex(columns=all_cases.columns)
    if include_diagnostics:
        return all_cases, fy_cases
    return narrow_cases(all_cases), narrow_cases(fy_cases)


HIDDEN_COLUMNS = [
    "date_review", "date_review_required", "subject_name_conflict",
    "recognized_charge_families", "underlying_charge_codes", "modifier_codes",
    "known_substantive_max_severity", "charge_severities", "n_unique_charges",
    "unmatched_charge_codes", "charge_review_required",
]


def narrow_cases(frame):
    result = frame.drop(columns=HIDDEN_COLUMNS, errors="ignore").copy()
    # This is a list of cleaned citations, not the removed numeric charge count.
    result = result.rename(columns={"criminal_charge_code": "unique_charges"})
    return result


def make_review_table(cases, lookup, claims, corrections=None):
    """One row per unresolved nonviolent case; suggestions never alter main CSVs.

    Optional report-level PDF corrections take precedence over spelling proposals.
    Corrected severity is explicitly labeled provisional when any guess is used.
    """
    classify = build_classifier(lookup)
    source = claims.copy()
    if "report_id" not in source:
        source["report_id"] = [f"source_row_{i + 1}" for i in range(len(source))]
    source = source.set_index("report_id")
    reviewed = pd.DataFrame()
    if corrections is not None:
        required = {"report_id", "criminal_charge_code", "verified_charge_codes"}
        if not required.issubset(corrections) or not corrections.report_id.is_unique:
            raise ValueError("Corrections require unique report_id, criminal_charge_code, verified_charge_codes")
        reviewed = corrections.set_index("report_id")
    candidates = set()
    for _, row in lookup.iterrows():
        tokens = split_codes(row["Penal Code Number"])
        if len(tokens) > 1 and row["Coarse Charge Ranking"] == "Violent Crime":
            continue
        for token in tokens:
            assessment = classify([token])
            if not assessment["unmatched_charge_codes"]:
                candidates.update(split_codes(assessment["recognized_charge_families"]))
    candidates = sorted(candidates)

    def suggest(token):
        parsed = parse_code(token)
        if parsed is None:
            return None
        namespace, section, subs = parsed
        # Compare only like namespaces and decimal structures; tied candidates
        # remain unresolved instead of being selected by lookup row order.
        scores = []
        for candidate in candidates:
            ns, number, parts = parse_code(candidate)
            if namespace and namespace != ns or ("." in section) != ("." in number):
                continue
            if subs != parts or section == number:
                continue
            scores.append((SequenceMatcher(None, section, number).ratio(), candidate))
        scores.sort(reverse=True)
        if scores and scores[0][0] >= 0.8 and (len(scores) == 1 or scores[0][0] > scores[1][0]):
            return scores[0][1]
        return None

    selected = cases.loc[cases["charge_review_required"] & cases["max_severity"].ne("Violent Crime").fillna(True)]
    result = narrow_cases(selected).drop(columns=["criminal_charge_code_raw"], errors="ignore")
    extra = []
    for _, row in selected.iterrows():
        values, notes, methods = [], [], set()
        for report_id in str(row["report_id"]).split(", "):
            if report_id not in source.index:
                raise ValueError(f"Missing original report: {report_id}")
            raw = source.at[report_id, "criminal_charge_code"]
            value = raw
            if report_id in reviewed.index:
                correction = reviewed.loc[report_id]
                if str(raw) != str(correction["criminal_charge_code"]):
                    raise ValueError(f"Stale PDF correction for {report_id}")
                if pd.notna(correction.verified_charge_codes) and str(correction.verified_charge_codes).strip():
                    value = correction.verified_charge_codes
                    methods.add("PDF-reviewed transcription")
                    notes.append(f"{report_id}: {raw} -> {value} [PDF-reviewed]")
            tokens = split_codes(value)
            replacements = []
            for token in tokens:
                if classify([token])["unmatched_charge_codes"]:
                    proposed = suggest(token)
                    if proposed:
                        methods.add("likely OCR misreading (unverified suggestion)")
                        notes.append(f"{token} -> {proposed} [unverified suggestion]")
                        token = proposed
                    else:
                        methods.add("unresolved: OCR, lookup gap, or subsection ambiguity")
                replacements.append(token)
            values.append("; ".join(replacements) if tokens else pd.NA)
            if not tokens:
                methods.add("missing charge text")
        updated = classify(values)
        guessed = any("unverified" in method for method in methods)
        extra.append({
            "criminal_charge_code": row["criminal_charge_code_raw"],
            "error_type": "; ".join(sorted(methods)),
            "corrected_code": unique_join(values, "; ") if notes else pd.NA,
            "corrected_max_severity": updated["max_severity"],
            "charge_severities": updated["charge_severities"],
            "correction_status": "unverified suggestion" if guessed else "still unresolved" if updated["unmatched_charge_codes"] or pd.isna(updated["max_severity"]) else "mapped after PDF review",
            "remaining_unmatched_codes": updated["unmatched_charge_codes"],
            "correction_notes": " | ".join(dict.fromkeys(notes)),
        })
    columns = ["criminal_charge_code", "error_type", "corrected_code", "corrected_max_severity", "charge_severities", "correction_status", "remaining_unmatched_codes", "correction_notes"]
    for col in columns:
        result[col] = [item[col] for item in extra]
    return result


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
    parser.add_argument("--include-boundary-crossing", action="store_true", help="WBC: include whole forms overlapping either FY boundary; default requires forms entirely within FY.")
    investigation = parser.add_mutually_exclusive_group()
    investigation.add_argument("--keep-investigation", dest="keep_investigation", action="store_true", help="Retain investigation-only forms (default).")
    investigation.add_argument("--exclude-investigation", dest="keep_investigation", action="store_false", help="Exclude investigation-only forms before grouping.")
    parser.set_defaults(keep_investigation=True)
    parser.add_argument("--corrections", type=Path, help="Optional report-specific PDF review CSV for the review output only.")
    args = parser.parse_args()
    claims, lookup = read_table(args.input, args.sheet), read_table(args.lookup, args.lookup_sheet)
    all_cases, fy_cases = clean_cases(
        claims, lookup, args.county, keep_investigation=args.keep_investigation, include_diagnostics=True,
        include_boundary_crossing=args.include_boundary_crossing)
    if all_cases.empty:
        raise ValueError("No eligible claim rows remain; no output files written.")
    slug = re.sub(r"[^a-z0-9]+", "_", all_cases["county"].iloc[0].lower()).strip("_")
    if not slug:
        raise ValueError("County name must contain at least one letter or digit.")
    review = make_review_table(all_cases, lookup, claims, read_table(args.corrections) if args.corrections else None)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for suffix, result in [("all", all_cases), ("2425", fy_cases)]:
        path = args.output_dir / f"{slug}_penalcases_{suffix}.csv"
        narrow_cases(result).to_csv(path, index=False, date_format="%Y-%m-%d")
        print(f"{path}: {len(result)} cases; {int(result['charge_review_required'].sum())} require charge review")
    path = args.output_dir / f"{slug}_no_penalmatch.csv"
    review.to_csv(path, index=False, date_format="%Y-%m-%d")
    print(f"{path}: {len(review)} nonviolent/unknown cases with unresolved charges; suggestions not applied to main outputs")
    conflicts = cr_serial_conflicts(all_cases)
    reviewed = REVIEWED_CR_SERIAL_CONFLICTS.get(all_cases["county"].iloc[0].strip().casefold(), set())
    conflicts = conflicts.loc[~conflicts.cr_serial.isin(reviewed)]
    if len(conflicts):
        listing = "; ".join(f"{serial}: {', '.join(group.county_case_number)}"
                            for serial, group in conflicts.groupby("cr_serial"))
        warnings.warn(f"{conflicts.cr_serial.nunique()} CR serials appear under more than one case number "
                      f"(possible misread years): {listing}", stacklevel=2)


if __name__ == "__main__":
    main()
