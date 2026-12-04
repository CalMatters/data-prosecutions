"""Resolve missing charges and alphabetic OCR contamination in San Diego."""

import re
import unicodedata

import pandas as pd

import argparse
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("penal_engine", Path(__file__).with_name("02_01_clean_penal_cases.py"))
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)


def missing_result(classify):
    result = classify([])
    result.update(max_severity="Other", charge_severities="Other",
                  unmatched_charge_codes="", charge_review_required=False)
    return result

COUNTY = "San Diego"

# ---------------------------------------------------------------------------
# MANUAL FORM FIXES (source-document entry errors, checked against the SCO PDFs)
# 02_01_clean_penal_cases.py reads this table (without running this script) and
# applies it to San Diego claims before duplicate detection and grouping.
# Keep the value a plain dict literal.
#   Jan-Apr 2025 p30 (and its reprint p98): BRANDON TAYLOR's form carries
#   SCD237678/P63608, but SCD237678 is ROBERT CHAVIRA's court number (Chavira's
#   own forms: SCD237678/ADB691). Taylor's invoice and his Apr-Jul 2025 form
#   (p95) list SCD113815, so the county mis-entered the number; Taylor and
#   Chavira stay separate cases. (Decided 2026-12-04.)
# ---------------------------------------------------------------------------
MANUAL_CASE_NUMBER_FIXES = {
    "SanDiego_Jan1_Apr30_DA_p30": {"county_case_number": "SCD113815/HC25943"},
    "SanDiego_Jan1_Apr30_DA_p98": {"county_case_number": "SCD113815/HC25943"},
}
# ----------------------------- END MANUAL FORM FIXES -----------------------------


def build_classifier(lookup):
    classify = engine.build_classifier(lookup)

    def assess(value):
        raw = "" if pd.isna(value) else str(value).strip()
        audit, corrected = [], []
        tokens = engine.split_codes(raw)
        tokens = [token for token in tokens if not re.fullmatch(r"\[?MISSING CHARGE\]?", token, re.I)]
        for token in tokens:
            if classify([token])["unmatched_charge_codes"]:
                # Remove alphabetic OCR intrusions from the numeric section only;
                # retain decimals, explicit non-PC namespaces and parenthetical suffixes.
                text = unicodedata.normalize("NFKD", token)
                text = "".join(c for c in text if not unicodedata.combining(c))
                tag = re.match(r"^\s*(HSC|WIC|UIC|VC|HS|WI)\s*:?(?=\s*\d)", text, re.I)
                prefix = tag[0] if tag else ""
                body = text[len(prefix):]
                pieces = re.split(r"(?=[({\[])", body, maxsplit=1)
                numeric = re.sub(r"[A-Za-z\s:]", "", pieces[0])
                # Keep a readable suffix such as the 'a' in PC245a, if present.
                suffix = re.search(r"(?<=\d)([A-Za-z]+)$", re.sub(r"PC$", "", pieces[0], flags=re.I))
                if suffix and len(pieces) == 1:
                    numeric += suffix[1]
                proposed = prefix + numeric + (pieces[1] if len(pieces) > 1 else "")
                check = classify([proposed]) if proposed else None
                if check and check["recognized_charge_families"] and not check["unmatched_charge_codes"]:
                    audit.append(f"{token} -> {check['recognized_charge_families']} [alphabetic OCR cleanup]")
                    token = check["recognized_charge_families"]
            corrected.append(token)
        result = classify(corrected) if tokens else missing_result(classify)
        result["charge_assignment_audit"] = " | ".join(dict.fromkeys(audit)) if raw else "Missing charge -> Other"
        return result

    return assess


def apply_corrections(frame, lookup):
    required = {"county", "case_id", "criminal_charge_code_raw"}
    if not required.issubset(frame):
        raise ValueError(f"Step-01 input requires {sorted(required)}")
    if frame.county.isna().any() or not frame.county.astype(str).str.strip().str.casefold().eq(COUNTY.casefold()).all():
        raise ValueError(f"Input must contain {COUNTY} cases only")
    if frame.case_id.isna().any() or not frame.case_id.is_unique:
        raise ValueError("case_id must be unique and nonmissing")
    classify = build_classifier(lookup)
    results = [classify(value) for value in frame.criminal_charge_code_raw]
    output = frame.copy()
    for column in classify(""):
        output[column] = [row[column] for row in results]
    output["unique_charges"] = output["criminal_charge_code"]
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("all_cases", type=Path)
    parser.add_argument("fy_cases", type=Path)
    parser.add_argument("--lookup", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    slug = COUNTY.lower().replace(" ", "_")
    inputs = [args.all_cases, args.fy_cases]
    outputs = [args.output_dir / f"{slug}_cases_penalcode_{suffix}.csv" for suffix in ("all", "2425")]
    for output in outputs:
        if any(output.resolve() == source.resolve() or (
            output.exists() and output.samefile(source)) for source in inputs):
            parser.error("Input and output must differ; preserve upstream audit files.")
    lookup = engine.read_table(args.lookup)
    results = [apply_corrections(engine.read_table(path), lookup) for path in inputs]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for suffix, output, result in zip(("all", "2425"), outputs, results):
        result.to_csv(output, index=False)
        review = result.loc[result.charge_review_required.astype(bool)]
        review.to_csv(args.output_dir / f"{slug}_remaining_review_{suffix}.csv", index=False)
        print(f"{output}: {len(result)} cases; {len(review)} require charge review")


if __name__ == "__main__":
    main()
