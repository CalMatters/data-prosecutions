"""Apply Monterey-specific typo corrections and partial-charge classification.

User-supplied source review identified PC4052(a) in the Oct-Dec FY24-25 file
as a likely original data-entry typo for PC4502(a), consistent with subsequent
forms. Apply that analytical assumption to Monterey only; this script does not
independently verify the PDFs or infer charge evidence from another fiscal year.
Unknown codes are retained for audit even when a recognized substantive charge
is used to assign the case maximum under the requested partial-match rule.
"""

import argparse
import importlib.util
from pathlib import Path

import pandas as pd

spec = importlib.util.spec_from_file_location(
    "penal_engine", Path(__file__).with_name("02_01_clean_penal_cases.py"))
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)
# The current lookup uses UI as a literal namespace, as in Madera.
engine.TAGS += "|UI"

# The sole unverified recommendation in the supplied Monterey step-01 review.
ACCEPTED_SUGGESTION = "HSC 11364"


def build_monterey_classifier(lookup):
    classify = engine.build_classifier(lookup)

    def assess(value):
        raw = "" if pd.isna(value) else str(value).strip()
        audit, values, typo, suggestion = [], [], False, False
        for token in engine.split_codes(raw):
            parsed = engine.parse_code(token)
            target = None
            if parsed:
                tag, section, subs = parsed
                if tag in (None, "PC") and section == "4052" and subs == ("a",):
                    target = "PC4502(a)"
                    method = "user-approved source data-entry typo assumption"
                    typo = True
                elif tag in (None, "PC", "HSC") and section == "11536" and subs == ():
                    target = ACCEPTED_SUGGESTION
                    method = "user-accepted unverified suggestion; not PDF-verified"
                    suggestion = True
            if target:
                check = classify([target])
                if not check["recognized_charge_families"] or check["unmatched_charge_codes"]:
                    raise ValueError(f"Accepted correction target is not recognized by lookup: {target}")
                audit.append(f"{token} -> {target} [{method}]")
                token = target
            values.append(token)
        result = classify(values if values else [value])
        partial = False
        if not raw:
            result.update(max_severity="Other", charge_severities="Other",
                          unmatched_charge_codes="", charge_review_required=False)
            audit.append("Missing charge text -> Other (not classifiable)")
        elif result["unmatched_charge_codes"] and pd.notna(result["known_substantive_max_severity"]):
            result["max_severity"] = result["known_substantive_max_severity"]
            result["charge_review_required"] = False
            partial = True
            audit.append(f"Used highest recognized substantive severity; unresolved codes retained: {result['unmatched_charge_codes']}")
        result.update({
            "source_typo_correction": typo,
            "accepted_unverified_suggestion": suggestion,
            "partial_charge_assignment": partial,
            "charge_assignment_audit": " | ".join(dict.fromkeys(audit)),
        })
        return result

    return assess


def apply_monterey_corrections(frame, lookup):
    required = {"county", "case_id", "criminal_charge_code_raw"}
    if not required.issubset(frame):
        raise ValueError(f"Step-01 input requires {sorted(required)}")
    if frame.county.isna().any() or not frame.county.astype(str).str.strip().str.casefold().eq("monterey").all():
        raise ValueError("Input must contain Monterey cases only")
    if frame.case_id.isna().any() or not frame.case_id.is_unique:
        raise ValueError("case_id must be unique and nonmissing")
    classify = build_monterey_classifier(lookup)
    assessments = [classify(value) for value in frame.criminal_charge_code_raw]
    result = frame.copy()
    for column in classify(""):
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
    inputs = [args.all_cases, args.fy_cases]
    outputs = [args.output_dir / f"monterey_cases_penalcode_{suffix}.csv" for suffix in ("all", "2425")]
    for output in outputs:
        if any(output.resolve() == source.resolve() or (
            output.exists() and output.samefile(source)) for source in inputs):
            parser.error("Use separate output paths to preserve the step-01 files.")
    lookup = engine.read_table(args.lookup)
    results = [apply_monterey_corrections(engine.read_table(path), lookup) for path in inputs]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for suffix, output, result in zip(("all", "2425"), outputs, results):
        result.to_csv(output, index=False)
        review = result.loc[result.charge_review_required.astype(bool)]
        review.to_csv(args.output_dir / f"monterey_remaining_review_{suffix}.csv", index=False)
        print(f"{output}: {len(result)} cases; {len(review)} require charge review")


if __name__ == "__main__":
    main()
