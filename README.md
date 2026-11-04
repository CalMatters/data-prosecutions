# Prosecution for Profit, Data & Methodology 

CalMatters reached out to 19 counties in California that currently contain at least one of 31 state prisons. State law (Penal Code 4750) stipulates that counties are entitled to reimbursements for expenses incurred while charging these cases against prisoners. Of the 19 counties with state prisons, 11 that responded to CalMatters' inquiries; 7 counties provided some form of PC4750 1A forms (which provide line-item records of incurred costs); among these, 5 counties provided forms disclosing expenses identifiable at the case level (e.g., contained un-redacted County Case Numbers). 

## Data Sources 

These records were generally provided as PDFs of manually scanned paper documents. CalMatters built custom scripts to convert each document into a uniform tabular format, and focused specifically on extracting the county case number (e.g., unique identifiers assigned to each case that a given DA's office took on); the amount of reimbursements incurred for that case; the amount of time a case was open for; and the number of hours that a District Attorney's office contributed to each case, differentiated by staff type (e.g., prosecutorial roles like the District Attorney or Deputy District Attorney; investigative roles, like Investigator; or secretarial roles). 

CalMatters applied a three-step processing approach to convert the underlying documents into digital tabular records: a) by rasterizing individual PDFs and attaching a scannable text layer to rasterized images via OCR, b) using a flexible regex matching process to extract text, and then c) organizing recognized text into a common tabular format. 

## Quick start
### Run the pipeline

After required inputs are in place under `./inputs/` (see above), run stages in order or use the combined recipe:


| Step                 | Command                          | 
| -------------------- | -------------------------------- | 
| Extract data from PDFs | `01_ocr_county_folder.py`, `02_extract4750_from_county_1A.py`, `03_fact_check4750.py`| 
| FY24-25 data case-by-case  | `02_01_clean_penal_cases.py` |
| Individual County Statistics | `TKTK`     | 
| Comparative Statics        | `TKTK`          | 
| Analysis exports     | `TKTK` | 
| Full sequence        | `TKTK`         | 

## Data Coverage 

### County Metadata 

The extent of data provided varies county to county. Some counties redacted subject information, as well as county case numbers assigned to unique cases. Under these circumstances, CalMatters could not verify the exact number of cases that elapsed during a given time period, and could only estimate an upper bound on the number of cases elapsed (as the number of unique reimbursements filed exceed the number of unique open cases).

Some counties also provided additional information on case status that others did not (such as the case outcome, the date it was closed, subject status, court ruling, etc.), as well as the role/level of the individuals who worked on the case.


<table>
  <thead>
    <tr>
      <th>County</th>
      <th>Filename of Processed Data</th>
      <th>Time range provided</th>
      <th>Notes</th>
    </tr>
  </thead>
  <tbody>
    <tr>
        <td>Amador</td>
        <td><code> [AMADOR TKTK] </code></td>
        <td> The data provider (State Controller's office) stated this data covered time periods from Oct 2024 to Dec 2025. Within the data provided, reimbursement periods ranged from April 2024 to Oct 2025. For comparative analyses, CalMatters subsetted data to include all cases whose end date fell within, whose start date fell within, or which incurred reimbursements over FY24-25 (July 2024 to June 2025). </td>
        <td> Amador County also provided PC4750 Form 1A data beginning in 2023. This data was not included for analytical purposes because it redacted the county case number.</td>
    </tr>
    <tr>
        <td>San Bernardino</td>
        <td>
            <code> SB Processed Data Link TKTK </code>
        </td>
        <td>The data provider (State Controller's office) stated this data covered time periods from Oct 2024 to Dec 2025.  Within the data provided, reimbursement periods ranged from July 2022 to June 2025. For comparative analyses, CalMatters subsetted data to include all cases whose end date fell within, whose start date fell within, or which incurred reimbursements over FY24-25 (July 2024 to June 2025). </td>
        <td> </td>
    </tr>
    <tr>
        <td> San Diego</td>
        <td><code>SB Processed Data Link TKTK</code></td>
        <td> The data provider (State Controller's office) stated this data covered time periods from Oct 2024 to Dec 2025.  Within the data provided, reimbursement periods ranged from  June 2024 to July 2025. For comparative analyses, CalMatters subsetted data to include all cases whose end date fell within, whose start date fell within, or which incurred reimbursements over FY24-25 (July 2024 to June 2025). </td>
        <td></td>
    </tr>
    <tr>
        <td>Madera</td>
        <td>code>Madera Processed Data Link TKTK</code></td>
        <td></td>
        <td>Within the data provided, reimbursement periods ranged from 2022 to Aug 2025.</td>
    </tr>
    <tr>
        <td>Monterey</td>
        <td><code>Monterey processed data TKTK</code></td>
        <td>Provided data was stated to cover reimbursements incurred from June 2024 to July 2025. Within the data provided, reimbursements ranged over July 2024 to Dec 2025, and no forms were noted as having covered reimbursements from May to June of 2025.</td>
        <td>CalMatters requested the State Controller's Office and Monterey County representatives for reimbursement forms for May through June of 2025.</td>
    </tr>
    <tr>
        <td>Marin</td>
        <td><code>Marin processed data TKTK</code>
        <td>Within the data provided, reimbursements ranged over April 2023 to October 2025.4</td>
        <td> County case numbers were redacted for 7 of 11 provided source files. Due to the small number of reimbursement claims submitted by Marin County, CalMatters opted to count individual reimbursement claim forms as representative of one unique case in comparative analyses, acknowledging that this could in practice overestimate the number of unique cases charged within the analyzed time period. </td>
    </tr>
    <tr>
        <td>Fresno</td>
        <td> Data not processed due to Redacted CCN </td>
        <td> Fresno time period TKTK </td>
        <td>County case numbers were redacted on Fresno County's PC4570 1A Forms, which provide line-item costs for reimbursements associated with a case. As such, CalMatters was unable to confirm the number of unique cases charged over the analyzed time period. However, CalMatters was still able to use supplied PC4570 1B Forms, which provide summary costs for total reimbursements associated with the DA's Office. Thus, PC4570 1B summary costs were used in comparative analyses. </td>
    </tr>
  </tbody>
</table>

### Data Dictionary
Each observation represents one case.


<table>
  <thead>
    <tr>
      <th>Field</th>
      <th>Description</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td>County Case Number</td>
      <td>
        <p>Identifier for penal case</p>
      </td>
    </tr>
    <tr>
      <td>report_id</td>
      <td>
        <p>Name of source PDF with page number as suffix</p>
      </td>
    </tr>
    <tr>
      <td>subject_name</td>
      <td>
        <p>If unredacted, the name of the defendant</p>
      </td>
    </tr>
    <tr>
      <td>total_claimed_amount</td>
      <td>
        <p>Total money owed in reimbursements</p>
      </td>
    </tr>
    <tr>
      <td>District Attorney Hours</td>
      <td>
        <p>Amador County: total hours filed by the District Attorney, summed across reimbursement claim forms for each case All other counties: total hours filed by prosecutorial roles (e.g., Deputy District Attorney, Deputy District Attorney II, etc.), summed across reimbursement claim forms for each case. </p>
      </td>
    </tr>
    <tr>
      <td>criminal_charge_code</td>
      <td>
        <p>List of penal charges for each case. If penal codes were added or dropped as the case went on, this field contains a list of all unique charges accrued over the lifetime of the case (e.g., may not exactly reflect the latest charges of a case).</p>
      </td>
    </tr>
    <tr>
      <td>case_status</td>
      <td>
        <p>Contains a descriptor of whether the case is currently open, and the date closed if the case was closed. Data detail varies by county; this field may contain a description of case outcome (such as sentence date, prosecution decline, felony plea, case dismissal). </p>
      </td>
    </tr>
    <tr>
      <td>date_range</td>
      <td>
        <p>Hyphen-separated field denoting the earliest date and latest date associated with a case's reimbursement claim form(s). Note that a case may last beyond or before the reimbursement claim forms for which CalMatters was able to obtain data; thus, the date range is a _conservative_ estimate for the period over which reimbursements may have been filed for the case.</p>
      </td>
    </tr>
    <tr>
      <td>max_severity</td>
      <td>
        <p> Editorial variable denoting the severity status of the charge associated with the case. If there were multiple charges, this variable assumes the severity of the most-severe charge. Severity status takes on one of four values: **violent crime** (violent felony classifiable as a "strike" under California's Three Strikes Law, including homicide, mayhem, rape, etc.); **institutional crime** (a felony not classifiable as a strike, such as simple battery; weapon or drug possession; property damage, etc.) and **nonviolent crime** (misdemeanors, such as owning a communications device). "Wobblers" (crimes that can be prosecuted as either a misdemeanor or felony), dependent on the subject background, were classified conservatively as felonies. The fourth value, **Legal Modifiers**, are sentence enhancements or other legal penalties charged in addition to the underlying crime For a comprehensive lookup mapping criminal charges to a severity classification, see <code> Penal Code Lookup </code>code>. </p>
      </td>
    </tr>
    <tr>
      <td>charge_severities</td>
      <td>
        <p>A list of the unique charge severities associated with all the case (takes on a maximum of four values). </p>
      </td>
      <tr>
  </tbody>
</table>

## Quick start

### Setup (first time running)

Clone into this repository and run:

1. **Install dependencies** (if not already installed):
  ```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
  ```

## Examples of Use

Provided scripts and datasets are used in [TKTK Prosecution for Profit Link], published November 2026.

## Data Use

If you use this dataset, please mention it was collected and cleaned by CalMatters. If you have any questions about this dataset, feel free to contact kate.li.karia@gmail.com

[CalMatters](https://calmatters.org/) is a nonpartisan, nonprofit journalism venture committed to explaining how California’s state Capitol works and why it matters.

