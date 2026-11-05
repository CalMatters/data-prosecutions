"""Resolve San Bernardino's reviewed OCR cases in the requested order.

1. Missing-only charge text is Other; missing text does not outweigh known charges.
2. Resolve an unknown section against initially recognized same-case sections when
   their digits match after removing periods. Preserve the recognized citation.
3. Only when no charge is recognized, try cleaned lookup keys, then progressively
   less specific suffixes, ending at the section. These are analytical assumptions
   based on the user's prior source review, not new PDF verification.
"""

import re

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

COUNTY = "San Bernardino"


def clean_key(token):
    text = re.sub(r"\s+", "", token.upper())
    text = re.sub(r"^(?:HSC|WIC|UIC|PC|HS|WI|VC):?", "", text)
    text = re.sub(r"(?:HSC|WIC|UIC|PC|HS|WI|VC)$", "", text)
    text = re.sub(r"[^A-Z0-9.]", "", text)
    # Retain only genuine decimal positions, not the trailing dot in 450(2A.).
    text = re.sub(r"(?<!\d)\.|\.(?!\d)", "", text)
    return text.lower()


def section_digits(key):
    match = re.match(r"\d+(?:\.\d+)?", key)
    return match[0].replace(".", "") if match else None


def code_namespace(token):
    match = re.search(r"^(HSC|WIC|UIC|PC|HS|WI|VC)|(?:HSC|WIC|UIC|PC|HS|WI|VC)$", re.sub(r"\s+", "", token.upper()))
    if not match:
        return None
    return engine.NAMESPACE.get(match[0], match[0])


def build_classifier(lookup):
    classify = engine.build_classifier(lookup)
    index = {}
    for _, row in lookup.dropna(subset=["Penal Code Number"]).iterrows():
        tokens = engine.split_codes(row["Penal Code Number"])
        if len(tokens) > 1 and str(row["Coarse Charge Ranking"]).strip() == "Violent Crime":
            continue
        for token in tokens:
            check = classify([token])
            if check["recognized_charge_families"] and not check["unmatched_charge_codes"]:
                for target in engine.split_codes(check["recognized_charge_families"]):
                    index.setdefault(clean_key(target), set()).add(target)

    def select(choices, token):
        ns = code_namespace(token)
        choices = sorted(code for code in choices if ns is None or code_namespace(code) == ns)
        if not choices:
            return None
        # Do not arbitrarily choose across conflicting severity or code namespaces.
        identities = {(code_namespace(code), classify([code])["charge_severities"]) for code in choices}
        return choices[0] if len(identities) == 1 else None

    def assess(value):
        raw = "" if pd.isna(value) else str(value).strip()
        audit = []
        # Separate repeated leading code tags without merging distinct citations.
        separated = re.sub(r"\s+(?=(?:PC|HSC|WIC|UIC|VC)\s*\d)", ";", raw, flags=re.I)
        if separated != raw:
            audit.append("Split adjacent code-prefixed citations")
        tokens = engine.split_codes(separated)
        has_missing = any(re.fullmatch(r"\[?MISSING CHARGE\]?", token, re.I) for token in tokens)
        tokens = [token for token in tokens if not re.fullmatch(r"\[?MISSING CHARGE\]?", token, re.I)]
        initial = classify(tokens)
        recognized = engine.split_codes(initial["recognized_charge_families"])
        corrected = []
        for token in tokens:
            if not classify([token])["unmatched_charge_codes"]:
                corrected.append(token)
                continue
            key = clean_key(token)
            digits = section_digits(key)
            target = select([code for code in recognized if digits and section_digits(clean_key(code)) == digits], token)
            if target:
                audit.append(f"{token} -> {target} [same-case section digits; inferred missing/misplaced period]")
            elif not recognized:
                match = re.match(r"(\d+(?:\.\d+)?)([a-z]?)", key)
                variants = [key]
                if match:
                    variants += [re.sub(r"\d+$", "", key) if key != match[1] else key,
                                 match[1] + match[2], match[1]]
                for variant in dict.fromkeys(variants):
                    target = select(index.get(variant, []), token)
                    if not target and variant:
                        # The engine also accepts a bare section when every
                        # subsection in that exact decimal family agrees.
                        check = classify([f"{code_namespace(token) or ''}{variant}"])
                        if check["recognized_charge_families"] and not check["unmatched_charge_codes"]:
                            target = check["recognized_charge_families"]
                    if target:
                        audit.append(f"{token} -> {target} [cleaned/suffix-reduced lookup key: {variant}]")
                        break
            corrected.append(target or token)
        result = classify(corrected) if raw else missing_result(classify)
        if has_missing:
            if not result["recognized_charge_families"]:
                previous = result["unmatched_charge_codes"]
                result = missing_result(classify)
                result["unmatched_charge_codes"] = previous
                audit.append("Missing charge with no recognized charges -> Other")
            else:
                audit.append("Ignored missing-charge marker; retained other charge evidence")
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
