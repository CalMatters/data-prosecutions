"""Apply Marin's updated lookup, accepted OCR correction and severity assumptions.

For an exact statute section with conflicting subsection-level severities but NO
subsection supplied, conservatively assume the most severe listed possibility.
This is an analytical upper-bound assumption, not proof of a particular offense
or subsection. Explicit subsections and decimal sections are never collapsed.
Bare PC245 is explicitly assigned Violent Crime under the user's rule.
"""

import argparse
from collections import defaultdict
import importlib.util
from pathlib import Path

import pandas as pd

spec = importlib.util.spec_from_file_location(
    "penal_engine", Path(__file__).with_name("02_01_clean_penal_cases.py"))
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)

# Accepted from Marin's step-01 review file; not independently PDF-verified.
ACCEPTED_OCR = {("PC", "2459", ("a",)): "PC245(a)"}


def namespace(tag, section):
    return tag or ("HSC" if section.startswith("113") else "PC")


def build_marin_classifier(lookup):
    engine.build_classifier(lookup)  # Validate categories and report lookup issues.
    entries, families = [], defaultdict(set)
    for _, row in lookup.dropna(subset=["Penal Code Number"]).iterrows():
        category = str(row["Coarse Charge Ranking"]).strip()
        tokens = engine.split_codes(row["Penal Code Number"])
        if category == "Violent Crime" and len(tokens) > 1:
            continue
        for token in tokens:
            parsed = engine.parse_code(token, strict=True)
            if parsed is None:
                continue
            tag, section, subs = parsed
            key = (namespace(tag, section), section)
            entries.append((token, category, key, subs))
            if category in engine.RANK:
                families[key].add(category)
    policies = {key: max(categories, key=engine.RANK.get)
                for key, categories in families.items() if len(categories) > 1}
    policies[("PC", "245")] = "Violent Crime"
    # Replace only exact bare entries; all subsection entries remain intact.
    rows = [(token, category) for token, category, key, subs in entries
            if not (subs == () and key in policies)]
    rows.extend((f"{tag} {section}", category) for (tag, section), category in policies.items())
    classify = engine.build_classifier(pd.DataFrame(
        rows, columns=["Penal Code Number", "Coarse Charge Ranking"]))

    def assess(value):
        tokens, audit, assumption, corrected = engine.split_codes(value), [], False, False
        values = []
        for token in tokens:
            parsed = engine.parse_code(token)
            if parsed:
                tag, section, subs = parsed
                key = (namespace(tag, section), section)
                replacement = ACCEPTED_OCR.get((*key, subs))
                if replacement:
                    check = classify([replacement])
                    if not check["recognized_charge_families"] or check["unmatched_charge_codes"]:
                        raise ValueError(f"Accepted correction no longer matches lookup: {replacement}")
                    audit.append(f"{token} -> {replacement} [user-accepted OCR suggestion; not PDF-verified]")
                    token, corrected = replacement, True
                elif subs == () and key in policies:
                    audit.append(f"{token}: no subsection; assumed {policies[key]} [highest listed severity]")
                    assumption = True
            values.append(token)
        result = classify(values if tokens else [value])
        result.update({
            "missing_subsection_assumption": assumption,
            "accepted_ocr_correction": corrected,
            "charge_assignment_audit": " | ".join(dict.fromkeys(audit)),
        })
        return result

    return assess


def apply_marin_corrections(frame, lookup):
    required = {"county", "case_id", "criminal_charge_code_raw"}
    if not required.issubset(frame):
        raise ValueError(f"Step-01 input requires {sorted(required)}")
    if frame.county.isna().any() or not frame.county.astype(str).str.strip().str.casefold().eq("marin").all():
        raise ValueError("Input must contain Marin cases only")
    if frame.case_id.isna().any() or not frame.case_id.is_unique:
        raise ValueError("case_id must be unique and nonmissing")
    classify = build_marin_classifier(lookup)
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
    outputs = [args.output_dir / f"marin_cases_penalcode_{suffix}.csv" for suffix in ("all", "2425")]
    for output in outputs:
        if any(output.resolve() == source.resolve() or (
            output.exists() and output.samefile(source)) for source in inputs):
            parser.error("Use separate output paths to preserve the step-01 files.")
    lookup = engine.read_table(args.lookup)
    results = [apply_marin_corrections(engine.read_table(path), lookup) for path in inputs]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for suffix, output, result in zip(("all", "2425"), outputs, results):
        result.to_csv(output, index=False)
        review = result.loc[result.charge_review_required.astype(bool)]
        review.to_csv(args.output_dir / f"marin_remaining_review_{suffix}.csv", index=False)
        print(f"{output}: {len(result)} cases; {len(review)} require charge review")


if __name__ == "__main__":
    main()
