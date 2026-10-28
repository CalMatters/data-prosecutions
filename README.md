# Data on Prosecution for Profit 

CalMatters reached out to 19 counties in California that currently contain at least one of 31 state prisons. State law (Penal Code 4750) stipulates that counties are entitled to reimbursements for expenses incurred while charging these cases against prisoners. Of the 19 counties with state prisons, 11 that responded to CalMatters' inquiries; 7 counties provided some form of PC4750 1A forms (which provide line-item records of incurred costs); among these, 5 counties provided forms disclosing expenses identifiable at the case level (e.g., contained un-redacted County Case Numbers). 

These records were generally provided as PDFs of manually scanned paper documents. CalMatters built custom scripts to convert each document into a uniform tabular format, and focused specifically on extracting the county case number (e.g., unique identifiers assigned to each case that a given DA's office took on); the amount of reimbursements incurred for that case; the amount of time a case was open for; and the number of hours that a District Attorney's office contributed to each case, differentiated by staff type (e.g., prosecutorial roles like the District Attorney or Deputy District Attorney; investigative roles, like Investigator; or secretarial roles). 

CalMatters applied a three-step processing approach to convert the underlying documents into digital tabular records: a) by rasterizing individual PDFs and attaching a scannable text layer to rasterized images via OCR, b) using a flexible regex matching process to extract text, and then c) organizing recognized text into a common tabular format. 

The extent of data provided varies county to county. Some counties redacted subject information, as well as county case numbers assigned to unique cases. Under these circumstances, CalMatters could not verify the exact number of cases that elapsed during a given time period, and could only estimate an upper bound on the number of cases elapsed (as the number of unique reimbursements filed exceed the number of unique open cases).

Some counties also provided additional information on case status that others did not (such as the case outcome, the date it was closed, subject status, court ruling, etc.), as well as the role/level of the individuals who worked on the case.


## County Metadata 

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

## Examples of Use

Provided scripts and datasets are used in [TKTK Prosecution for Profit Link], published November 2026.

## Data Use

If you use this dataset, please mention it was collected and cleaned by CalMatters. If you have any questions about this dataset, feel free to contact kate.li.karia@gmail.com

[CalMatters](https://calmatters.org/) is a nonpartisan, nonprofit journalism venture committed to explaining how California’s state Capitol works and why it matters.

