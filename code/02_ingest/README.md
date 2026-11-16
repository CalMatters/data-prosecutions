# 02) Ingestion Process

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
