"""Reclassify grouped Madera cases using the current lookup and explicit rules."""

import argparse
import importlib.util
from pathlib import Path
import re

import pandas as pd

spec = importlib.util.spec_from_file_location(
    "penal_engine", Path(__file__).with_name("02_01_clean_penal_cases.py"))
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)
# Madera's lookup explicitly uses UI; preserve it as its own namespace.
engine.TAGS += "|UI"


def build_madera_classifier(lookup):
    classify = engine.build_classifier(lookup)

    def assess(value):
        raw = "" if pd.isna(value) else str(value).strip()
        audit = []
        # Explicit Other conditions take precedence if mixed with HABEAS text.
        special = (
            "Other" if not raw or re.search(r"DEATH|INVESTIGATION", raw, re.I)
            else "Habeas Corpus" if re.search(r"HABEAS", raw, re.I) else None
        )
        if special:
            result = classify([])
            result.update({
                "criminal_charge_code": raw,
                "max_severity": special,
                "charge_severities": special,
                "unmatched_charge_codes": "",
                "charge_review_required": False,
                "madera_assignment_rule": "special text category",
                "charge_assignment_audit": f"Charge text assigned to {special}",
            })
            return result

        values = []
        # Keep slash alternatives together, but never dismiss an unrelated
        # unmatched comma/semicolon-separated charge elsewhere in the case.
        for group in re.split(r"[,;\n]+", raw):
            if not group.strip():
                continue
            corrected = []
            for token in engine.split_codes(group):
                parsed = engine.parse_code(token)
                if parsed and parsed[1] == "13204":
                    replacement = re.sub(r"(?<!\d)13204(?:\.0+)?(?![\d.])", "1320", token)
                    check = classify([replacement])
                    if check["recognized_charge_families"] and not check["unmatched_charge_codes"]:
                        audit.append(f"{token} -> {replacement} [user-approved OCR correction]")
                        token = replacement
                corrected.append(token)
            assessment = classify(corrected)
            if "/" in group and assessment["recognized_charge_families"]:
                values.append(assessment["recognized_charge_families"])
                if assessment["unmatched_charge_codes"]:
                    audit.append(
                        f"{group.strip()}: ignored {assessment['unmatched_charge_codes']} "
                        "[slash group has recognized charge(s)]")
            else:
                values.extend(corrected)
        result = classify(values)
        result.update({
            "madera_assignment_rule": "lookup + explicit correction" if audit else "lookup",
            "charge_assignment_audit": " | ".join(dict.fromkeys(audit)),
        })
        return result

    return assess


def apply_madera_corrections(frame, lookup):
    required = {"county", "case_id", "criminal_charge_code_raw"}
    if not required.issubset(frame):
        raise ValueError(f"Step-01 input requires {sorted(required)}")
    if frame["county"].isna().any() or not frame["county"].astype(str).str.strip().str.casefold().eq("madera").all():
        raise ValueError("Input must contain Madera cases only")
    if frame["case_id"].isna().any() or not frame["case_id"].is_unique:
        raise ValueError("case_id must be unique and nonmissing")
    classify = build_madera_classifier(lookup)
    result = frame.copy()
    assessments = [classify(value) for value in frame["criminal_charge_code_raw"]]
    columns = classify("").keys()
    for column in columns:
        result[column] = [row[column] for row in assessments]
    result["unique_charges"] = result["criminal_charge_code"]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("all_cases", type=Path)
    parser.add_argument("fy_cases", type=Path)
    parser.add_argument("--lookup", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    lookup = engine.read_table(args.lookup)
    inputs = [args.all_cases, args.fy_cases]
    outputs = [args.output_dir / f"madera_cases_penalcode_{suffix}.csv" for suffix in ("all", "2425")]
    for output in outputs:
        if any(output.resolve() == source.resolve() or (
            output.exists() and output.samefile(source)) for source in inputs):
            parser.error("Choose separate output paths; preserve the step-01 files.")
    results = [apply_madera_corrections(engine.read_table(path), lookup) for path in inputs]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for suffix, output, result in zip(("all", "2425"), outputs, results):
        result.to_csv(output, index=False)
        review = result.loc[result["charge_review_required"].astype(bool)]
        review.to_csv(args.output_dir / f"madera_remaining_review_{suffix}.csv", index=False)
        print(f"{output}: {len(result)} cases; {len(review)} require charge review")


if __name__ == "__main__":
    main()
