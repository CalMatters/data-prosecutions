
# Overview 

This directory contains the code to generate the underlying data frames that feed charts in DataWrapper. 

Refer to graphics-prosecutions for source code for custom visuals. 

There are three categories of visuals/analysis:

- Type 1: Prosecution amount 
  - Fig 1a: # cases per county 
  - Fig 1a: $ value of cases per county 
- Type 2: Prosecutions relative to DA Budget
  - Fig 2a: $ value vs DA Budget
  - Fig 2b: % of DA Budget from Cases vs. $ Value of Cases
  - Fig 2c: # cases vs DA Budget 
- Type 3
  - Fig 3a: Prosecutions by severity 
  - Fig 3b: Cost of cases, given severity 

To generate the df (drawing from [county]_penal_cases.csv files) which underlies any of these graphics, run: 

```
python code/03_analysis/[fig #]_[scriptname].py 
```

For instance, to generate the df which underlies Fig 1b: 

```
python code/03_analysis/01b_total_spent_pp.py 
```

