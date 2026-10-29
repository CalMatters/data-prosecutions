# 02) Ingestion Process

This step takes the source data (  [county]_priority_claims.csv  ) and transforms it into `county_penal_cases.csv`. There are three main differences between `priority_claims` and `penal_cases,` wherein `penal_cases`: 

1. Subsets to time period FY24-25;
2. Groups by county case number, so multiple claims for the same case are aggregated together;
3. Assigns a severity status to each case, using the severity mapping in `data/source/penal_code_lookup.xlsx`

Input: 
- `[county]_priority_claims.csv`

Output: 
- `[county]_penal_cases_all.csv` (all cases)
- `[county]_penal_cases_2425.csv` (FY24-25 cases)

To run:

```
python clean_penal_cases.py [county]_priority_claims.csv penal_code_lookup.xlsx --county [County] --data/data-extracts/data_penalcases results
```
