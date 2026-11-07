# 02) Ingestion Process

## San Diego and San Bernardino

Each county's step-02 and step-03 scripts include their own CSV validation and
export logic; no extra helper script is needed. Step 02 imports the existing
`02_01_clean_penal_cases.py` beside it for the general charge classifier, matching
the other counties. Step 03 requires only pandas and the Python standard library.
Run from the repository root:

```bash
python code/02_ingest/02_02_clean_penal_cases_SanDiego.py \
  sandiego-test/san_diego_penalcases_all.csv \
  sandiego-test/san_diego_penalcases_2425.csv \
  --lookup data/data-source/penal_code_lookup.xlsx \
  --output-dir sandiego-test/0202_dir

python code/02_ingest/02_02_clean_penal_cases_SanBernardino.py \
  sanbernardino-test/san_bernardino_penalcases_all.csv \
  sanbernardino-test/san_bernardino_penalcases_2425.csv \
  --lookup data/data-source/penal_code_lookup.xlsx \
  --output-dir sanbernardino-test/0202_dir

for period in all 2425; do
  python code/02_ingest/02_03_trunc_penal_cases_SanDiego.py \
    sandiego-test/0202_dir/san_diego_cases_penalcode_${period}.csv \
    --output sandiego-test/0203_dir/san_diego_cases_penalcode_${period}.csv
  python code/02_ingest/02_03_trunc_penal_cases_SanBernardino.py \
    sanbernardino-test/0202_dir/san_bernardino_cases_penalcode_${period}.csv \
    --output sanbernardino-test/0203_dir/san_bernardino_cases_penalcode_${period}.csv
done
```

San Diego assigns missing-only charges `Other`. For unmatched charges it removes
alphabetic OCR intrusions in the numeric section, including accents (`Pce6e9` or
`Pce6e9` with accented e becomes 69), and requires the result to match lookup.
Decimal points, readable subdivisions and explicit non-PC namespaces are preserved.

San Bernardino applies these rules in order:

1. Missing-only charges receive `Other`; missing placeholders do not outweigh
   recognized charges. Grouped raw text already omits blank report charge values.
2. Unknown sections can match initially recognized sections in the same case
   when their digits agree after removing periods, such as 45015 and 4501.5.
   Conflicting candidate categories or namespaces are not arbitrarily resolved.
3. If there are no recognized charges, clean punctuation/whitespace, try a full
   lookup match, then progressively reduce trailing suffixes to subdivision and
   section. Accept section fallback only when the general engine can classify it
   unambiguously. Split adjacent code-prefixed citations before these comparisons.

This does not infer a missing decimal against the entire lookup or borrow evidence
across periods. All repairs appear in `charge_assignment_audit`. Unknown charges
remain visible. Step 03 selects 12 reader-facing columns without altering rows,
dates, monetary amounts, hours or selected values; audit outputs remain in 0202_dir.

Validated with the November 5 lookup (148.5a explicitly assigned Nonviolent Crime):
San Diego has 235 all-period and 182 FY cases, both with zero review flags. San
Bernardino has 231 all-period cases with two remaining review flags, and 71 FY
cases with zero flags. The remaining all-period codes are standalone PC45015
(no same-case decimal counterpart) and PC2887(c)(2)(a) alongside PC243.4(a).
Run tests with `python -m unittest discover -s tests -p 'test_sd_sb_ingestion.py'`.

This step takes the source data (`[county]_priority_claims.csv`) and transforms it into `county_penal_cases.csv`. There are three main differences between `priority_claims` and `penal_cases,` wherein `penal_cases`: 

1. Subsets to time period FY24-25;
2. Groups by county case number, so multiple claims for the same case are aggregated together;
3. Assigns a severity status to each case, using the severity mapping in `data/source/penal_code_lookup.xlsx`

Input: 
- `[county]_priority_claims.csv`

Output: 
- `[county]_penal_cases_all.csv` (all cases)
- `[county]_penal_cases_2425.csv` (FY24-25 cases)

## Script Overview

`02_01_clean_penal_cases.py` transforms source data (transcriptions of reimbursement data) into cleaned penal cases. To execute this transformation for a given county, run:

```
python code/02_ingest/02_01_clean_penal_cases.py  
  data/data-extracts/data-extracts-reports/[county]_priority_claims.csv 
  data/data-source/penal_code_lookup.xlsx  
  --county [County] 
  --output-dir data/data-extracts/data_penalcases  
```

Depending on the county, downstream patches are applied on a county-level basis for further standardization. (For example, running `02_01_clean_penal_cases.py` on Amador reimbursement data produces 200 cases that require further charge review.) To execute downstream changes, run (Amador as an example): 

```
python code/02_ingest_02_02_clean_penal_cases_Amador.py
  data/data-extracts/data_penalcases/amador_penalcases_all.csv #previous output for all cases 
  data/data-extracts/data_penalcases/amador_penalcases_2425.csv #previous output for FY24-25 cases
  --claims data/data-extracts/data-extracts-reports/Amador_priority_claims.csv \ #Amador only; insert input claim data 
  --lookup data/data-source/penal_code_lookup.xlsx \  #reference penal code severity assignment table
  --reviews code/02_ingest/02_02_AMADOR_manualreview.csv \ #Amador only; reference a manual review table to patch unrecognized codes
  --output-dir data/data-extracts/data_penalcases
```
This produces an auditable overview of the df (with raw penal code columns as well as the recognized charges they were mapped to). If you are interested in inspecting or reproducing penal charges, the  output of this command (`python code/02_ingest_02_02...`) is the file to inspect. For a reference file on choices behind the process of recognizing penal charges, refer to the 02_Amador_README in this repository. 

For a cleaned version that matches data in `data/data-extracts/data_penalcases`, run:

```
python code/02_ingest/02_03_trunc_penal_cases_Amador.py \
  data/data-extracts/data_penalcases/amador_cases_penalcode_all.csv \ # previous output 
  --output data/data-extracts/data_penalcases/amador_cases_penalcode_all.csv # new output 

```
