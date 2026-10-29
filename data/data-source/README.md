# Data Sources

- **PRA Requests**: PRA Requests were sent to the State Controller and the 19 counties which contain a state prison. Includes:
  - Form 1As (line-item costs);
  - Form 1Bs (summary costs) associated with each county's PC4750 reimbursements. 
- **CA Department of Corrections**: Monthly total population reports from the [CA DOC's 2024](https://www.cdcr.ca.gov/research/2024-monthly-total-population-report-tpop1-archive/) and [2025 archive](https://www.cdcr.ca.gov/research/2025-monthly-total-population-tpop1-archive/)to construct prison population estimate for each county from July 2024 to June 2025.
  - Estimates were collected across all months for a facility, then averaged across months to construct a yearly population estimate.
  - For counties which contained multiple institutions that referred cases to the county DA office, averaged population estimates were summed across facilities to construct a county-wide estimate of the total prison population. 
- **County District Attorney FY 2025 & FY 2026 Budget Proposals**: Fiscal year budget proposals were used to estimate each county's DA Office budget. DA Office Budget was used: 
  - If actual FY24-25 expenditures were available (e.g., in FY25-26 county budget proposals), these expenditures were used; 
  - Otherwise, proposed budgets (in FY24-25 budget proposal reports) were used
- **Penal Code Lookup**: `penal_code_lookup.xlsx`, editorial document mapping unique penal codes to a custom mapping ("Nonviolent Crime," "Institutional Crime," "Violent Crime"). All penal codes were consulted against California's Legislative Information website; charges designated as felonies and as strikes under CA's Three Strikes were designated as violent crimes; charges designated as felonies that could not be designated as strikes were classified as institutional crimes; all other charges were designated as misdemeanors. Charges that could be designated as either a felony or misdemeanor depending on subject background were designated conservatively as felonies. 
