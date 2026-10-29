#!/usr/bin/env python3
"""Check existing Form 1A CSV values against Form 1B and DA salary cells.

Uses existing OCR, never changes source data or infers a correction. Requires
pandas, pdfplumber, and extract4750_from_county_1A.py beside this script.
A binary zero means mismatch OR unable to verify; read the status column.
"""
import argparse
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from difflib import SequenceMatcher
from pathlib import Path
import re
import pandas as pd
import pdfplumber
from extract4750_from_county_1A import FormPage, normalized, word_lines


def number(value, dash_zero=False):
    """Strict decimal parsing: never guess OCR digits or turn blanks into zero."""
    raw = str(value).strip().strip('$ |')
    if dash_zero and raw in {'-', '–', '—', '~'}:
        return Decimal(0)
    if re.fullmatch(r'\d+,\d{2}', raw):
        raw = raw.replace(',', '.')
    if not re.fullmatch(r'(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?', raw):
        return None
    try:
        return Decimal(raw.replace(',', ''))
    except InvalidOperation:
        return None


def name_key(value):
    if pd.isna(value):
        return ''
    return normalized(str(value))


def page_number(row):
    value = row.get('page_number')
    if pd.notna(value):
        n = float(value)
        if n.is_integer() and n > 0:
            return int(n)
        raise ValueError('Invalid page_number')
    match = re.search(r'_p(\d+)$', str(row.get('report_id', '')))
    if not match or int(match[1]) < 1:
        raise ValueError('Need page_number or report_id ending in _pNUMBER')
    return int(match[1])


def resolve_pdf(folder, source):
    # Source-file identity is required: names must never join across documents.
    path = Path(folder) / str(source)
    if path.is_file():
        return path
    matches = list(Path(folder).rglob(Path(str(source)).name))
    if len(matches) != 1:
        raise ValueError(f'Expected one PDF for {source}; found {len(matches)}')
    return matches[0]


def summary_rows(page, page_no):
    """Extract summary names/amounts as separate cells around the PC column.

    Require summary headings; Form 1A totals and attachments cannot become
    summary records. Preserve unreadable amounts and raw rows for review.
    """
    words = page.extract_words()
    text = normalized(' '.join(w['text'] for w in words))
    is_summary = ('SUMMARYREPORT' in text or 'SUMMARYOFFORM1A' in text) and 'CLAIMEDAMOUNT' in text
    if not is_summary:
        return [], False
    records = []
    for line in word_lines(words, 4):
        # A subdivision token locates each data row and separates the name.
        pc = next((i for i,w in enumerate(line) if re.match(r'^4750\s*\(', w['text'])), None)
        if pc is None or pc == 0:
            continue
        name = ' '.join(w['text'] for w in line[:pc])
        name = re.sub(r'^\s*\d+[.,]?\s*', '', name).strip(' |_[]{}.,')
        if not name_key(name):
            continue  # Unfilled summary template rows are not subject records.
        amount = ' '.join(w['text'] for w in line[pc+1:]).strip()
        records.append({'Form 1B Subject Name': name, 'Form 1B Page': page_no,
                        'Form 1B Raw Amount': amount, 'Form 1B Raw Row': ' '.join(w['text'] for w in line),
                        'Total Claimed Amount (Form 1B)': number(amount)})
    return records, True


def match_header(name, amount, summaries, tolerance=Decimal('1.00')):
    result = {'Total Claimed Amount (Form 1B)': None, '1A/1B Claimed Amount Match': 0,
              'Header Check Status': 'name_not_found', 'Form 1B Candidate Count': 0}
    key = name_key(name)
    if not key:
        result['Header Check Status'] = 'missing_1a_name'
        return result
    candidates = [s for s in summaries if name_key(s['Form 1B Subject Name']) == key]
    method = 'exact_normalized_name'
    if not candidates:
        # Conservative fuzzy suggestion, never auto-certify a fuzzy name match.
        scores = [(SequenceMatcher(None,key,name_key(s['Form 1B Subject Name'])).ratio(), s) for s in summaries]
        suggestions = [s for score,s in scores if score >= .90]
        result['Form 1B Candidate Count'] = len(suggestions)
        if suggestions:
            result['Header Check Status'] = 'possible_name_match_needs_review'
            result['Suggested Form 1B Names'] = '; '.join(s['Form 1B Subject Name'] for s in suggestions)
        return result
    result['Form 1B Candidate Count'] = len(candidates)
    if len(candidates) != 1:
        # Do not select using the amount being checked: that would be circular.
        result['Header Check Status'] = 'ambiguous_name_multiple_summary_rows'
        result['Candidate Form 1B Amounts'] = '; '.join(str(s['Form 1B Raw Amount']) for s in candidates)
        return result
    result.update(candidates[0])
    result['Name Match Method'] = method
    a, b = number(amount), candidates[0]['Total Claimed Amount (Form 1B)']
    if a is None or b is None:
        result['Header Check Status'] = 'missing_or_unreadable_amount'
    else:
        result['Claimed Amount Difference'] = a-b
        result['1A/1B Claimed Amount Match'] = int(abs(a-b) <= Decimal(str(tolerance)))
        result['Header Check Status'] = 'matched' if result['1A/1B Claimed Amount Match'] else 'amount_mismatch'
    return result


def extract_da_cells(page):
    """Read rate and EMPLOYEE SALARIES independently from the input CSV hours.

    Form-relative column boundaries exclude fringe benefits and total salary
    plus benefits. The DA label establishes a local row baseline; its two word
    centers estimate slight slope. Missing text remains missing, not zero.
    This still shares the OCR source and form geometry with the extractor;
    arithmetic agreement cannot certify the original scan or detect all errors.
    """
    form = FormPage(page)
    region = form.box(-.02, 195, .25, 245)
    label = form.anchor('DISTRICT ATTORNEY', region, include_prefix=False)
    if label is None:
        raise ValueError('DA row label not found')
    label_words = form.region_words(label)
    da_words = [w for w in label_words if normalized(w['text']) in {'DISTRICT','ATTORNEY'}]
    if len(da_words) != 2:
        raise ValueError('DA row label ambiguous')
    da_words.sort(key=lambda w:w['x0'])
    centers = [((w['x0']+w['x1'])/2,(w['top']+w['bottom'])/2) for w in da_words]
    (x0,y0),(x1,y1) = centers
    slope = (y1-y0)/(x1-x0)
    if abs(slope) > .12:
        raise ValueError('DA row slope too uncertain')
    def cell(left,right):
        lo = form.left+(left-54)*form.scale
        hi = form.left+(right-54)*form.scale
        selected=[]
        for w in form.words:
            x,y=(w['x0']+w['x1'])/2,(w['top']+w['bottom'])/2
            if lo <= x < hi and abs(y-(y0+slope*(x-x0))) <= 4*form.scale:
                selected.append(w)
        return ' '.join(w['text'] for w in sorted(selected,key=lambda w:w['x0']))
    rate, salary = cell(300,355), cell(355,416)
    return {'Hourly Rate': number(rate), 'Employee Salaries': number(salary,dash_zero=True),
            'DA Raw Hourly Rate': rate, 'DA Raw Employee Salaries': salary}


def check_salary(hours, rate, salary, tolerance=Decimal('.01')):
    h,r,s=number(hours),number(rate),number(salary)
    result={'Hour Salary Match':0}
    if any(v is None for v in (h,r,s)):
        result['Hours Check Status']='missing_or_unreadable_value'
    else:
        # Decimal half-up gives 6.5 * 98.27 = 638.76 (not exact float equality).
        expected=(h*r).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
        result.update({'Calculated Employee Salaries':expected,'Salary Difference':expected-s})
        result['Hour Salary Match']=int(abs(expected-s)<=Decimal(str(tolerance)))
        result['Hours Check Status']='matched' if result['Hour Salary Match'] else 'salary_mismatch'
    return result


def fact_check(df, pdf_folder, check='both', amount_tolerance=1, salary_tolerance=.01):
    """Return (one-row-per-input results, extracted 1B rows, PDF scan issues).

    Input columns and order/index are retained. No join expands or drops rows.
    Page failures get match=0 and a reason, never a guessed correction.
    """
    if check not in {'header','line-items','both'}:
        raise ValueError('check must be header, line-items, or both')
    required={'source_file','subject_name'}
    if check in {'header','both'}: required.add('total_claimed_amount')
    if check in {'line-items','both'}:
        required.add('District Attorney Hours')
        if not {'page_number','report_id'} & set(df.columns):
            raise ValueError('Need page_number or report_id')
    if required-set(df): raise ValueError(f'Missing columns: {sorted(required-set(df))}')
    if amount_tolerance < 0 or salary_tolerance < 0: raise ValueError('Tolerances must be nonnegative')
    records=df.to_dict('records'); summaries_all=[]; issues=[]
    for row in records:
        row['Subject Name (Form 1A)']=row['subject_name']
        if check in {'header','both'}:
            row['Total Claimed Amount (Form 1A)']=row['total_claimed_amount']
        if check in {'line-items','both'}:
            row['DA Reported Hours']=row['District Attorney Hours']
    groups={}
    for i,row in enumerate(records): groups.setdefault(str(row['source_file']),[]).append(i)
    for source,indices in groups.items():
        print(f'Checking {source} ({len(indices)} input rows)',flush=True)
        try:
            path=resolve_pdf(pdf_folder,source)
            with pdfplumber.open(path) as pdf:
                summaries=[]
                if check in {'header','both'}:
                    # Read the opening summary block, ending at the first case form.
                    # Later attachments/repeated summary copies must not join this block.
                    for n,page in enumerate(pdf.pages,1):
                        try:
                            found,is_summary=summary_rows(page,n)
                            if not is_summary and summaries:
                                text=normalized(page.extract_text() or '')
                                if 'COSTREPORT' in text and 'COUNTYCASENUMBER' in text:
                                    break
                            summaries.extend(found)
                            if is_summary and not found:
                                issues.append({'source_file':source,'page_number':n,'issue':'summary_page_no_readable_rows'})
                        except Exception as exc:
                            issues.append({'source_file':source,'page_number':n,'issue':str(exc)})
                        finally: page.close()
                    summaries_all.extend(dict(s,source_file=source) for s in summaries)
                cache={}
                for i in indices:
                    row=records[i]
                    row['Subject Name (Form 1A)']=row['subject_name']
                    if check in {'header','both'}:
                        row['Total Claimed Amount (Form 1A)']=row['total_claimed_amount']
                        row.update(match_header(row['subject_name'],row['total_claimed_amount'],summaries,amount_tolerance))
                        if not summaries: row['Header Check Status']='no_readable_form1b_rows'
                    if check in {'line-items','both'}:
                        row['DA Reported Hours']=row['District Attorney Hours']
                        try:
                            n=page_number(row)
                            if not 1<=n<=len(pdf.pages): raise ValueError('Page outside PDF')
                            if n not in cache:
                                page=pdf.pages[n-1]
                                try: cache[n]=extract_da_cells(page)
                                finally: page.close()
                            row.update(cache[n])
                            row.update(check_salary(row['DA Reported Hours'],row['Hourly Rate'],row['Employee Salaries'],salary_tolerance))
                        except Exception as exc:
                            row.update({'Hour Salary Match':0,'Hours Check Status':'source_extraction_failed','Hours Check Detail':str(exc)})
        except Exception as exc:
            for i in indices:
                if check in {'header','both'}: records[i].update({'1A/1B Claimed Amount Match':0,'Header Check Status':'pdf_read_failed','Header Check Detail':str(exc)})
                if check in {'line-items','both'}: records[i].update({'Hour Salary Match':0,'Hours Check Status':'pdf_read_failed','Hours Check Detail':str(exc)})
    result=pd.DataFrame(records,index=df.index) if records else df.copy()
    # Consistent output schema even when every source fails or input is empty.
    columns=['Subject Name (Form 1A)']
    if check in {'header','both'}: columns+=['Total Claimed Amount (Form 1A)','Total Claimed Amount (Form 1B)','1A/1B Claimed Amount Match','Header Check Status']
    if check in {'line-items','both'}: columns+=['DA Reported Hours','Hourly Rate','Employee Salaries','Hour Salary Match','Hours Check Status']
    for col in columns:
        if col not in result: result[col]=pd.NA
    assert len(result)==len(df)
    return result,pd.DataFrame(summaries_all),pd.DataFrame(issues,columns=['source_file','page_number','issue'])


def fact_check_total_claimed_amounts(df,pdf_folder,tolerance=1):
    """Return the header-check DataFrame; no changes to the input DataFrame."""
    return fact_check(df,pdf_folder,'header',amount_tolerance=tolerance)[0]


def fact_check_da_hours(df,pdf_folder,tolerance=.01):
    """Return the DA-hours-check DataFrame; missing evidence yields match=0."""
    return fact_check(df,pdf_folder,'line-items',salary_tolerance=tolerance)[0]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input-csv',required=True)
    parser.add_argument('--pdf-folder',required=True)
    parser.add_argument('--check',choices=['header','line-items','both'],default='both')
    parser.add_argument('--out-dir',default='fact_check_results')
    parser.add_argument('--amount-tolerance',type=float,default=1)
    parser.add_argument('--salary-tolerance',type=float,default=.01)
    args=parser.parse_args()
    df=pd.read_csv(args.input_csv,dtype={'county_case_number':str,'subject_cdcr_number':str})
    out=Path(args.out_dir);out.mkdir(parents=True,exist_ok=True)
    stem=Path(args.input_csv).stem
    target=out/f'{stem}_fact_checked.csv'
    if target.resolve()==Path(args.input_csv).resolve(): parser.error('Output must not overwrite input')
    result,summaries,issues=fact_check(df,args.pdf_folder,args.check,args.amount_tolerance,args.salary_tolerance)
    result.to_csv(target,index=False)
    flags=[c for c in ['1A/1B Claimed Amount Match','Hour Salary Match'] if c in result]
    review=result[result[flags].eq(0).any(axis=1)]
    review.to_csv(out/f'{stem}_fact_check_review.csv',index=False)
    if args.check!='line-items':
        summaries.to_csv(out/f'{stem}_form1b_rows.csv',index=False)
        issues.to_csv(out/f'{stem}_pdf_scan_issues.csv',index=False)
    print(f'Wrote {len(result)} rows to {target}; {len(review)} rows need review.')


if __name__=='__main__': main()
