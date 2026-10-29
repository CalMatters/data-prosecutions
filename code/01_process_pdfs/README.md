# Overview

Code files in the `01_process_pdfs` directory process source files (PDF scans), and convert them into `[county]_priority_claims.csv` files (one CSV for each input directory/county). 

Run the following scripts, in this order:

- `01_ocr_county_folder.py`
  - **Input**: A directory of PC4750 Form 1A & Form 1B Claims, collected as PDFs
  - **Output**: Same directory as above, but with a scannable text layer attached to all files
  - **Overview**:
    - Checks source native text; if no text layer is present, rasterize image and use `pdfplumber` package to perform OCR
    - For large PDFs: conduct this process in batches, to ensure that downstream errors don't corrupt all output. Default batch size = 100 pages (`-chunk-pages 100`).
- `02_extract4750_from_county_1A.py`
  - **Input**: A directory of PC4750 Form 1A & Form 1B claims with scannable text layers attached (e.g., the output of `01_ocr_county_folder.py`
  - **Output**: A dataframe (CSV) where one observation corresponds to one reimbursement form
  - **Overview**:: Searches for a) a Form 1A header, which contains case metadata (e.g., subject name; county case number; criminal charge code; dates, etc.) as well as b) line-item costs (e.g., role, hours billed) by anchoring on certain expected text inputs and building a grid through typical number of pixels 
- `03_fact_check4750.py`
  - **Input**: Files processed from 02_extract4750_from_county1A.py 
  - **Output**: Error log, where applicable, if cases where reimbursement claims merit manual review or code adjustment 
  - **Overview**: Conducts two levels of fact-checking:
    - sums line-item costs, to ensure that the sum of costs matches the total printed reimbursement cost,  within a certain tolerance level (e.g, $0.01);
    - cross-references the sum of reimbursements (sum of 1A values) against total reimbursements (1B printed total)
