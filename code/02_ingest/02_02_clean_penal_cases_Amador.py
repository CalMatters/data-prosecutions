"""Patch grouped Amador outputs with report-specific PDF corrections.

Loads 02_01_clean_penal_cases.py alongside this file, or via PENAL_CASES_ENGINE.
Original claims are required
because grouped raw strings no longer identify which charges belong to each report.
Provisional notebook-style aliases/nearest matches require --allow-provisional.
"""

import argparse
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
import re
import importlib.util
import os

import pandas as pd

ENGINE_PATH = Path(os.environ.get("PENAL_CASES_ENGINE", Path(__file__).with_name("02_01_clean_penal_cases.py")))
_spec = importlib.util.spec_from_file_location("penal_engine", ENGINE_PATH)
_engine = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_engine)
FY_END, FY_START, RANK = _engine.FY_END, _engine.FY_START, _engine.RANK
build_classifier, claim_periods, parse_code = _engine.build_classifier, _engine.claim_periods, _engine.parse_code
read_table, split_codes, unique_join = _engine.read_table, _engine.split_codes, _engine.unique_join


DEFAULT_REVIEWS = Path(__file__).with_name("02_02_AMADOR_manualreview.csv")

# ---------------------------------------------------------------------------
# MANUAL FORM FIXES (PDF spot checks: case numbers, CDCR numbers, claimed amounts)
# Report-level overrides for fields OCR misread (case identifiers, claimed amounts).
# 02_01_clean_penal_cases.py reads this table (without running this script) and
# applies it to Amador claims before duplicate detection and grouping, so a
# fixed form joins its real case. Keep the value a plain dict literal.
#   May 27 2025 p139: OCR read the field label "(04) COUNTY CASE NUMBER" and
#   no CDCR number. PDF shows RYAN GARNER, 24CR34441, BW3332; it repeats
#   May 27 2025 p50 (same amount and billing month), so it is then dropped
#   as a duplicate.
# ---------------------------------------------------------------------------
MANUAL_CASE_NUMBER_FIXES = {
    "May 27 2025_scanned_v2_p139": {"county_case_number": "24CR34441", "subject_cdcr_number": "BW3332"},
    # Case numbers OCR misread (PDF checked 2026-11-29)
    "May 14 2025_scanned_v2_p75": {"county_case_number": "23CR33356"},    # KIMBERLY KJONAAS; OCR 230R39356
    "July 8 2025_scanned_v2_p109": {"county_case_number": "23CR32885"},   # DAVID SIGANOFF; OCR took CDCR P33670
    "July 8 2025_scanned_v2_p75": {"county_case_number": "22CR31945"},    # OCR left case number blank
    "September 2 2025_scanned_v2_p21": {"county_case_number": "24CR34015"},   # TRACY BLACKWELL; OCR left blank
    "September 16 2025_scanned_v2_p100": {"county_case_number": "93339"},     # ANTHONY MARTINEZ; OCR left blank
    "May 14 2025_scanned_v2_p135": {"county_case_number": "21CR30351"},   # TYRONE SOTOLONGO; OCR 24CR30351 (serial 30351)
    "September 30 2025_scanned_v2_p229": {"county_case_number": "13CR21496"},   # JOSE VEGA; OCR 18CR21496 (serial 21496)
    # OCR read the field labels "(04) COUNTY CASE NUMBER" / "(03) SUBJECT'S CDCR
    # NUMBER" (PDF checked 2026-11-29). Costs Apr 16-21 2025; charges
    # 4501.5PC, 1170.12(a)(d)PC are corrected in 02_02_AMADOR_manualreview.csv.
    "September 2 2025_scanned_v2_p106": {
        "subject_name": "RYAN PURRY", "county_case_number": "24CR33651", "subject_cdcr_number": "BB7079",
        "District Attorney Hours": 0.5, "Legal Secretary Hours": 1.0, "Sr. Admin. Analyst Hours": 0.25,
        "total_claimed_amount": 187.79, "month": "4", "year": "2025",
        "case_status": "4/18/2025-SENTENCED, NO CONTEST FELONY PLEA"},
    # Costs Mar 4-25 2025.
    "August 7 2025_scanned_v2_p32": {
        "subject_name": "DIJON BREWER", "county_case_number": "93054", "subject_cdcr_number": "AM2205",
        "District Attorney Hours": 1.0, "D.A. Investigator Hours": 0.5, "Legal Secretary Hours": 1.5,
        "Sr. Admin. Analyst Hours": 0.25, "total_claimed_amount": 380.38, "month": "3", "year": "2025",
        "case_status": "In Process"},
    # Claimed amounts OCR misread (PDF line 19, checked 2026-11-29)
    "August 7 2025_scanned_v2_p123": {"total_claimed_amount": 1142.24},   # OCR 41,142.24
    "May 14 2025_scanned_v2_p67": {"total_claimed_amount": 1245.61},      # MICHAEL JENNISON; OCR 4,245.61
    "May 14 2025_scanned_v2_p29": {"total_claimed_amount": 122.09},       # KOBE CHARLES; OCR 422.09
    "May 27 2025_scanned_v2_p141": {"total_claimed_amount": 1931.57},     # RICKY LUCERO; OCR 4,931.57
    "May 27 2025_scanned_v2_p143": {"total_claimed_amount": 1363.77},     # WALTER MALDONADO; OCR 4,363.77
    "July 22 2025_scanned_v2_p184": {"total_claimed_amount": 1306.78},    # MARQUISE HILEY; OCR 4,306.78
    "Jan 15 2025_scanned_v2_p204": {"total_claimed_amount": 2606.92},     # PHILLIP ZAMORA; OCR 2,806.92
}
# ----------------------------- END MANUAL FORM FIXES -----------------------------
# These are the notebook's provisional aliases, NOT PDF-verified corrections.
ALIAS_GROUPS = {
    "4501": "4601 4801 4901 4504 4507 45071 450I1 A501",
    "4502": "4602 4802 4902 A502", "4500": "4800 A500",
    "1170.12": "1170 1176 1179 11790 41170 14170 4170 1470 1770 412 12",
    "182": "482 1182", "4532": "4832", "4573": "4873 4673",
    "4570": "4670", "69": "B9 G9 6B9 69O", "314": "S14 S314",
    "550": "555 SE0", "487": "478", "664": "864", "1203.2": "12103",
    "11357": "113571", "11351": "11361 11381", "11352": "11952",
    "11378": "11978", "187": "192", "245": "243",
}
ALIASES = {source: target for target, sources in ALIAS_GROUPS.items() for source in sources.split()}


def clean_entity_code(value):
    """Section (decimals intact) plus first alphabetic subdivision, without code tag."""
    if pd.isna(value):
        return ""
    text = re.sub(r"HSC|WIC|PC|HS|WI|VC|UIC", "", str(value).upper())
    text = re.sub(r"[^A-Z0-9.(){}\[\]]", "", text)
    match = re.match(r"[^0-9]*([0-9]+(?:\.[0-9]+)*)(.*)", text)
    if not match:
        return ""
    section = re.sub(r"\.0+$", "", match[1])
    tail = re.sub(r"[^A-Z0-9]", "", match[2])
    subdivision = tail[0].lower() if tail and tail[0].isalpha() else ""
    return section + subdivision


def build_entity_lookup(candidates, classify):
    """Prefer an explicit section/subdivision entry over deeper paragraphs."""
    by_key = {}
    for code in candidates:
        by_key.setdefault(clean_entity_code(code), []).append(code)

    @lru_cache(None)
    def resolve(key):
        if not key:
            return None
        choices = by_key.get(key, [])
        direct = [code for code in choices if len(parse_code(code)[2] or ()) <= 1]
        choices = direct or choices
        if choices:
            ratings = {classify([code])["charge_severities"] for code in choices}
            return sorted(choices)[0] if len(ratings) == 1 else None
        # A unanimous section-level lookup may cover an unlisted subdivision.
        result = classify([key])
        return result["recognized_charge_families"] if not result["unmatched_charge_codes"] else None

    return resolve


def repair_lookup_entities(values, classify, lookup_match):
    """Repair within-report split decimals, OCR 5s, then truncated subdivisions."""
    repaired_values, audit = [], []
    for value in values:
        tokens = split_codes(value)
        repaired, i = [], 0
        while i < len(tokens):
            token = tokens[i]
            # Only adjacent tokens in the SAME report may be joined.
            if i + 1 < len(tokens):
                following = tokens[i + 1]
                left, right = clean_entity_code(token), clean_entity_code(following)
                short = re.fullmatch(r"\d{1,2}[a-z]?", right)
                unknown_right = bool(classify([following])["unmatched_charge_codes"])
                short_case = bool(re.search(r"PC\W*$", following, re.I)) and not re.search(r"PC", token, re.I)
                combined_case = bool(classify([token])["unmatched_charge_codes"])
                if re.fullmatch(r"\d+", left) and short and unknown_right and (short_case or combined_case):
                    target = lookup_match(left + "." + right)
                    if target:
                        repaired.append(target)
                        audit.append(f"{token}; {following} -> {target} [lookup decimal repair; heuristic]")
                        i += 2
                        continue
            if classify([token])["unmatched_charge_codes"]:
                # Only replace this OCR sequence in the section, not its suffix.
                numeric_text = token
                method = "cleaned section/subdivision lookup"
                # split_codes uppercases text: sharp-s becomes SS.
                if re.search(r"^[^([{]*\u00ac(?:\u00df|SS)", token, re.I):
                    numeric_text = re.sub(r"\u00ac(?:\u00df|SS)", "5", token, flags=re.I)
                    method = "OCR 5 substitution + cleaned lookup"
                target = lookup_match(clean_entity_code(numeric_text))
                if target:
                    repaired.append(target)
                    audit.append(f"{token} -> {target} [{method}; heuristic]")
                    i += 1
                    continue
            repaired.append(token)
            i += 1
        repaired_values.append("; ".join(repaired) if tokens else value)
    return repaired_values, list(dict.fromkeys(audit))


def resolve_case_entities(values, classify):
    """Resolve unknowns only against this case's initially recognized citations.

    Guesses never become targets for further guesses. Equal-strength targets with
    different lookup categories are left unresolved. Raw text stays in the audit.
    """
    assessment = classify(values)
    targets = split_codes(assessment["recognized_charge_families"])
    resolved, audit = [], []
    for value in values:
        tokens = split_codes(value)
        if not tokens:
            resolved.append(value)
        for token in tokens:
            if not classify([token])["unmatched_charge_codes"]:
                resolved.append(token)
                continue
            cleaned = clean_entity_code(token)
            matches = []
            for target in targets:
                candidate = clean_entity_code(target)
                if not cleaned or not candidate:
                    continue
                if cleaned == candidate:
                    score, method = (4, len(cleaned)), "cleaned equality"
                elif len(cleaned) >= 3 and cleaned in candidate:
                    score, method = (3, len(cleaned)), "contained fragment"
                elif len(cleaned) < 3 and (candidate.startswith(cleaned) or candidate.endswith(cleaned)):
                    score, method = (2, len(cleaned)), "short edge fragment"
                else:
                    length = SequenceMatcher(None, cleaned, candidate, autojunk=False).find_longest_match().size
                    if length < 3:
                        continue
                    score, method = (1, length), "shared consecutive characters"
                matches.append((score, target, method))
            if matches:
                best = max(item[0] for item in matches)
                choices = sorted(item for item in matches if item[0] == best)
                categories = {classify([item[1]])["charge_severities"] for item in choices}
                if len(categories) == 1:
                    _, target, method = choices[0]
                    resolved.append(target)
                    audit.append(f"{token} -> {target} [case entity resolution: {method}; heuristic]")
                    continue
            resolved.append(token)
    return resolved, list(dict.fromkeys(audit))


def apply_amador_corrections(all_cases, fy_cases, claims, lookup, reviews, *, allow_provisional=False, resolve_entities=True):
    """Return patched (all_cases, fy_cases), preserving rows, money, hours and dates.

    Entity resolution first uses the lookup for cleaned and repaired citations,
    then recognized charges within the same period/case for fragment matching.
    `max_severity` remains missing if evidence is insufficient. Provisional mode
    supplies a best-effort analytical assignment but NEVER
    clears charge_review_required for guessed/incompletely mapped charges.
    """
    source = claims.copy().reset_index(drop=True)
    for frame, label in [(source, "claims"), (reviews, "reviews")]:
        required = {"report_id", "criminal_charge_code"}
        if not required.issubset(frame):
            raise ValueError(f"{label} requires {sorted(required)}")
        if frame.report_id.isna().any() or not frame.report_id.is_unique:
            raise ValueError(f"{label} requires unique, nonmissing report_id values")
    if "verified_charge_codes" not in reviews:
        raise ValueError("Reviews require verified_charge_codes")
    if "county" in source:
        counties = set(source.county.dropna().astype(str).str.strip().str.casefold())
        if counties != {"amador"}:
            raise ValueError("This script only accepts Amador claims")
    source.report_id = source.report_id.astype(str)
    source = source.set_index("report_id", drop=False)
    reviewed = reviews.copy()
    reviewed.report_id = reviewed.report_id.astype(str)
    reviewed = reviewed.set_index("report_id", drop=False)
    common = source.index.intersection(reviewed.index)
    changed = source.loc[common, "criminal_charge_code"].fillna("").ne(
        reviewed.loc[common, "criminal_charge_code"].fillna(""))
    if changed.any():
        raise ValueError(f"Raw charges changed since PDF review: {common[changed].tolist()[:10]}")
    classify = build_classifier(lookup)
    # Only individually classifiable lookup citations can be provisional targets.
    candidates = set()
    for _, row in lookup.iterrows():
        tokens = split_codes(row["Penal Code Number"])
        if len(tokens) > 1 and row["Coarse Charge Ranking"] == "Violent Crime":
            continue
        for token in tokens:
            result = classify([token])
            if result["recognized_charge_families"] and not result["unmatched_charge_codes"]:
                candidates.add(result["recognized_charge_families"])
    candidates = sorted(candidates)
    if not candidates:
        raise ValueError("No usable lookup entries")
    lookup_match = build_entity_lookup(candidates, classify)

    def normalized(value):
        # Punctuation recovery from the reference notebook; no decimal truncation.
        text = re.sub(r"(?<=\d),(?=\.\d)", "", str(value))
        return re.sub(r"(?<=\d),(?=\d{1,2}(?:[({]|PC))", ".", text, flags=re.I)

    @lru_cache(None)
    def provisional_token(token):
        parsed = parse_code(token)
        prefix = re.sub(r"^(?:HSC|WIC|PC|HS|WI)", "", re.sub(r"\s+", "", token.upper()))
        fragment = re.match(r"[A-Z0-9$]+(?:\.\d+)?", prefix)
        if fragment is None or not re.search(r"\d", fragment[0]):
            return token, "unresolved"
        section = parsed[1] if parsed else fragment[0]
        main, dot, decimal = section.partition(".")
        alias = ALIASES.get(main)
        if alias:
            target = alias + (dot + decimal if dot and "." not in alias else "")
            choices = [code for code in candidates if parse_code(code)[1] == target]
            categories = {classify([code])["known_substantive_max_severity"] for code in choices}
            # Do not pick arbitrarily between subsection-dependent categories.
            if choices and len({str(value) for value in categories}) == 1:
                return choices[0], "provisional_alias"
        # Unlike the old family-only fallback, preserve decimal section structure.
        pool = [code for code in candidates if ("." in parse_code(code)[1]) == ("." in section)]
        if not pool:
            return token, "unresolved"
        target = max(pool, key=lambda code: SequenceMatcher(None, section, parse_code(code)[1]).ratio())
        return target, "forced_nearest"

    @lru_cache(None)
    def report_correction(report_id):
        raw = source.at[report_id, "criminal_charge_code"]
        has_review = report_id in reviewed.index and pd.notna(reviewed.at[report_id, "verified_charge_codes"]) and bool(str(reviewed.at[report_id, "verified_charge_codes"]).strip())
        value = reviewed.at[report_id, "verified_charge_codes"] if has_review else raw
        audit, used_provisional = [], False
        if has_review:
            audit.append(f"{report_id}: PDF-reviewed -> {value}")
        if allow_provisional and pd.notna(value):
            repaired = normalized(value)
            if repaired != value:
                audit.append(f"{report_id}: provisional punctuation repair: {value} -> {repaired}")
                used_provisional = True
            corrected = []
            for token in split_codes(repaired):
                result = classify([token])
                if result["unmatched_charge_codes"]:
                    target, method = provisional_token(token)
                    if method != "unresolved":
                        audit.append(f"{report_id}: {token} -> {target} [{method}]")
                        used_provisional = True
                    corrected.append(target)
                else:
                    corrected.append(token)
            value = "; ".join(corrected)
        return value, has_review, used_provisional, audit

    # AMADOR FORM 1B RECONCILIATION: date forms by batch billing month, as 02_01 does.
    if "source_file" in source:
        source = _engine.assign_batch_billing_month(source.copy())
    starts, ends = claim_periods(source.reset_index(drop=True))
    fy_ids = set(source.index[(starts.le(FY_END) & ends.ge(FY_START) & ends.ge(starts)).to_numpy()])

    def patch(frame, fiscal=False):
        required = {"case_id", "county", "report_id", "n_reports", "criminal_charge_code_raw"}
        if not required.issubset(frame):
            raise ValueError(f"Grouped input requires {sorted(required)}; use 02_01_clean_penal_cases.py outputs")
        if not frame.case_id.is_unique:
            raise ValueError("Grouped case_id values must be unique")
        result = frame.copy()
        updates = []
        for _, row in frame.iterrows():
            if str(row["county"]).strip().casefold() != "amador":
                raise ValueError("Grouped input must contain Amador only")
            ids = str(row["report_id"]).split(", ")
            if len(ids) != int(row["n_reports"]) or len(ids) != len(set(ids)):
                raise ValueError("Cannot reconstruct report IDs; supply unambiguous original report IDs")
            absent = set(ids) - set(source.index)
            if absent:
                raise ValueError(f"Original claims missing report IDs: {sorted(absent)[:5]}")
            if fiscal and not set(ids).issubset(fy_ids):
                raise ValueError("FY input includes outside-year or undated reports")
            expected = unique_join(source.loc[ids, "criminal_charge_code"])
            actual = "" if pd.isna(row["criminal_charge_code_raw"]) else row["criminal_charge_code_raw"]
            if expected != actual:
                raise ValueError(f"Grouped raw charges do not match original claims for {row['case_id']}")
            corrected = [report_correction(report_id) for report_id in ids]
            values = [item[0] for item in corrected]
            entity_audit = []
            # Never use forced-nearest guesses as evidence for entity matching.
            if resolve_entities and not any(item[2] for item in corrected):
                values, lookup_audit = repair_lookup_entities(values, classify, lookup_match)
                values, entity_audit = resolve_case_entities(values, classify)
                entity_audit = lookup_audit + entity_audit
            assessment = classify(values)
            provisional = any(item[2] for item in corrected)
            # Optional highest-known assignment mirrors the notebook's analytical
            # intent without pretending remaining unknown codes were deciphered.
            if allow_provisional and pd.isna(assessment["max_severity"]) and pd.notna(assessment["known_substantive_max_severity"]):
                assessment["max_severity"] = assessment["known_substantive_max_severity"]
                provisional = True
            assessment["charge_review_required"] |= provisional
            status = "unresolved" if pd.isna(assessment["max_severity"]) else "provisional" if assessment["charge_review_required"] else "resolved"
            assessment.update({
                "unique_charges": assessment["criminal_charge_code"],
                "entity_resolution_used": bool(entity_audit),
                "entity_resolution_count": len(entity_audit),
                "entity_resolution_audit": " | ".join(entity_audit),
                "max_severity_before_amador_review": row.get("max_severity_before_amador_review", row.get("max_severity", pd.NA)),
                "pdf_reviewed_report_count": sum(item[1] for item in corrected),
                "charge_edge_case": provisional,
                "amador_assignment_status": status,
                "criminal_charge_code_for_classification": unique_join(values, "; "),
                "charge_assignment_audit": " | ".join([note for item in corrected for note in item[3]] + entity_audit),
            })
            updates.append(assessment)
        if updates:
            for col in updates[0]:
                result[col] = [item[col] for item in updates]
        return result

    return patch(all_cases), patch(fy_cases, fiscal=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("all_cases", type=Path)
    parser.add_argument("fy_cases", type=Path)
    parser.add_argument("--claims", type=Path, required=True)
    parser.add_argument("--lookup", type=Path, required=True)
    parser.add_argument("--reviews", type=Path, default=DEFAULT_REVIEWS)
    parser.add_argument("--output-dir", type=Path, default=Path("amador_corrected"))
    parser.add_argument("--allow-provisional", action="store_true")
    parser.add_argument("--no-entity-resolution", action="store_true", help="Disable same-case heuristic matching for comparison.")
    args = parser.parse_args()
    results = apply_amador_corrections(
        read_table(args.all_cases), read_table(args.fy_cases), read_table(args.claims),
        read_table(args.lookup), read_table(args.reviews), allow_provisional=args.allow_provisional,
        resolve_entities=not args.no_entity_resolution)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for suffix, result in zip(["all", "2425"], results):
        path = args.output_dir / f"amador_cases_penalcode_{suffix}.csv"
        if path.resolve() in {args.all_cases.resolve(), args.fy_cases.resolve()}:
            raise ValueError("Choose a different output directory; preserve the general-engine outputs")
        result.to_csv(path, index=False)
        print(path, result["amador_assignment_status"].value_counts().to_dict() if len(result) else {})
        if len(result):
            print(f"{int(result.charge_review_required.sum())} cases require severity review; "
                  f"{int(result.entity_resolution_used.sum())} cases used heuristic entity resolution")
            result.loc[result.charge_review_required].to_csv(
                args.output_dir / f"amador_remaining_review_{suffix}.csv", index=False)


if __name__ == "__main__":
    main()
