#!/usr/bin/env python3
"""Extract Monterey Form 1A claims from a native-text (digital) PDF packet.

Monterey's packets are exported from Excel/Acrobat with a real text layer, so no
OCR is needed. Each Form 1A page is read with ``pdftotext -layout`` and parsed
line by line. Output rows follow the schema of
``data/data-extracts/data-extracts-reports/monterey_priority_claims.csv``.

Usage::

    python extract4750_monterey_native.py \\
        --pdf 'data/data-source/Monterey $195,068_1A.pdf' \\
        --source-file 'Monterey $195,068_1A.pdf' \\
        --out monterey_may_jun_2025.csv --review-dir review/

Checks performed per page (failures are written to the review CSV, and the
page's quality_flags record them):
  * line-item totals sum to line (12); (12) + (14) + (16) + (17) == (19)
  * each line item: salaries + fringe == total
Packet-level checks: sum of line (19) vs. the 1B summary total, and the 1B
per-subject amounts vs. the 1A amounts (multiset match by amount).

Pages without a text layer (e.g. scanned SCO audit backup appended at the end)
are reported and skipped, never extracted, so they cannot double-count claims.
"""

import argparse
import hashlib
import re
import subprocess
from collections import Counter
from pathlib import Path

import pandas as pd

COLUMNS = ['county', 'report_id', 'source_file', 'page_number', 'county_case_number',
           'start_date', 'end_date', 'date', 'date_type', 'total_claimed_amount',
           'criminal_charge_code', 'da_hours', 'source_pdf', 'searchable_pdf', 'page_end',
           'form_index', 'row_type', 'include_in_claim_totals', 'amount_type', 'amount_unit',
           'total_method', 'da_hours_scope', 'da_hours_method', 'text_method', 'quality_flags']

AMT = r'\$?\s*\(?-?[\d,]*\.?\d+\)?'
LINE_ITEM = re.compile(
    r'^\s*(?P<name>[A-Za-z][A-Za-z .,\'-]*?)\s+(?P<code>[A-I])\s+(?P<hours>\d+(?:\.\d+)?)\s+'
    r'(?P<rate>\$?\d[\d,]*\.\d+)\s+(?P<sal>' + AMT + r')\s+(?P<fringe>' + AMT + r')\s+'
    r'(?P<total>' + AMT + r')\s*$')


def page_text(pdf, page):
    return subprocess.run(['pdftotext', '-layout', '-f', str(page), '-l', str(page), str(pdf), '-'],
                          capture_output=True, text=True, check=True).stdout


def n_pages(pdf):
    out = subprocess.run(['pdfinfo', str(pdf)], capture_output=True, text=True, check=True).stdout
    return int(re.search(r'Pages:\s+(\d+)', out).group(1))


def money(s):
    if s is None:
        return None
    s = s.replace('$', '').replace(',', '').strip()
    if s in {'', '-'}:
        return 0.0
    neg = s.startswith('(') and s.endswith(')')
    return -float(s.strip('()')) if neg else float(s)


def after_label(lines, label):
    """Text on the first non-empty line after the line containing ``label``."""
    for i, ln in enumerate(lines):
        if label in ln:
            for nxt in lines[i + 1:i + 3]:
                if nxt.strip():
                    return nxt
            return ''
    return None


def labeled_amount(text, label):
    m = re.search(re.escape(label) + r'.*?(\$?\s*[\d,]+\.\d{2}|\s-\s*$)\s*$', text, re.M)
    return money(m.group(1)) if m else None


def parse_1a(text):
    lines = text.splitlines()
    flags, rec = [], {}
    subj = after_label(lines, "(02) Subject's Name")
    rec['subject_name'] = re.split(r'\s{2,}', subj.strip())[0] if subj and subj.strip() else ''
    cdcr = after_label(lines, "(03) Subject's CDCR Number") or ''
    cd = re.split(r'\s{2,}', cdcr.strip())
    rec['subject_cdcr_number'] = cd[0] if cd and not re.match(r'(?i)from', cd[0]) else ''
    case = after_label(lines, '(04) County Case Number') or ''
    parts = re.split(r'\s{2,}', case.strip())
    rec['county_case_number'] = parts[0] if parts and re.match(r'^[\w-]+$', parts[0]) and 'PC' not in parts[0] else ''
    inst = after_label(lines, '(05) Name of') or ''
    parts = [p for p in re.split(r'\s{2,}', inst.strip()) if p]
    rec['prison'] = parts[0] if parts else ''
    rec['criminal_charge_code'] = ' '.join(parts[1:]) if len(parts) > 1 else ''
    m = re.search(r'FROM:?\s*(\d{1,2}/\d{1,2}/\d{4}).*?TO:?\s*(\d{1,2}/\d{1,2}/\d{4})', text, re.I | re.S)
    rec['start_date'], rec['end_date'] = (m.group(1), m.group(2)) if m else (None, None)

    items, unparsed = [], []
    start = next((i for i, l in enumerate(lines) if re.search(r'Benefits|Bene.ts', l) and 'Fringe' not in l
                  and 'Total Salaries' not in l), None)
    hdr = next((i for i, l in enumerate(lines) if '(10)' in l), None)
    end = next((i for i, l in enumerate(lines) if '(11) Total Salaries' in l), None)
    if hdr is None or end is None:
        flags.append('line_item_table_not_found')
    else:
        for ln in lines[hdr + 1:end]:
            if not ln.strip():
                continue
            mm = LINE_ITEM.match(ln)
            if mm:
                d = mm.groupdict()
                items.append({'name': d['name'].strip(), 'code': d['code'], 'hours': float(d['hours']),
                              'rate': money(d['rate']), 'sal': money(d['sal']),
                              'fringe': money(d['fringe']), 'total': money(d['total'])})
            elif re.search(r'\d', ln) and not re.search(r'Classi|Activity|Ac vity|Worked|\(\w\)\s', ln) \
                    and not re.fullmatch(r'[\s$-]+', ln):
                unparsed.append(ln.strip())
    rec['items'] = items
    rec['line12'] = labeled_amount(text, '(12) Total Salaries')
    rec['line14'] = labeled_amount(text, '(14) Total Indirect Costs')
    rec['line16'] = labeled_amount(text, '(16) Total Other Direct Charges') or 0.0
    rec['line17'] = labeled_amount(text, '(17) Total First-Line Supervision') or 0.0
    rec['line19'] = labeled_amount(text, '(19) Total Claimed Amount')

    if unparsed:
        flags.append('unparsed_line_item_rows:' + ' | '.join(unparsed))
    for it in items:
        if abs(it['sal'] + it['fringe'] - it['total']) > 0.02:
            flags.append(f"line_item_sal_plus_fringe_ne_total:{it['name']}")
    if items and rec['line12'] is not None and abs(sum(i['total'] for i in items) - rec['line12']) > 0.05:
        flags.append(f"line_items_sum_{sum(i['total'] for i in items):.2f}_ne_line12_{rec['line12']:.2f}")
    if rec['line19'] is None:
        flags.append('line19_missing')
    elif rec['line12'] is not None and rec['line14'] is not None:
        calc = rec['line12'] + rec['line14'] + rec['line16'] + rec['line17']
        if abs(calc - rec['line19']) > 0.05:
            flags.append(f'components_{calc:.2f}_ne_line19_{rec["line19"]:.2f}')
    rec['flags'] = flags
    return rec


def parse_1b(text):
    out = []
    for ln in text.splitlines():
        m = re.match(r'^\s*(?P<name>\S.*?)\s{2,}PC 4750\(\w\)\s+\$?(?P<amt>[\d,]+\.\d{2})\s*$', ln)
        if m:
            out.append((m.group('name').strip(), money(m.group('amt'))))
    return out


def iso(d):
    m, dd, y = d.split('/')
    return f'{int(y):04d}-{int(m):02d}-{int(dd):02d}'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pdf', required=True)
    ap.add_argument('--source-file', help='source_file value (default: PDF basename)')
    ap.add_argument('--source-dir', default='data/data-source', help='prefix for source_pdf column')
    ap.add_argument('--out', required=True)
    ap.add_argument('--review-dir', required=True)
    ap.add_argument('--expected-total', type=float)
    args = ap.parse_args()

    pdf = Path(args.pdf)
    source_file = args.source_file or pdf.name
    rid = 'MON-' + hashlib.sha256(source_file.encode()).hexdigest()[:10]
    review = Path(args.review_dir)
    review.mkdir(parents=True, exist_ok=True)

    rows, details, items_out, summary_1b, skipped = [], [], [], [], []
    for p in range(1, n_pages(pdf) + 1):
        t = page_text(pdf, p)
        if not t.strip():
            skipped.append({'page_number': p, 'reason': 'no_text_layer (scanned page; not extracted)'})
            continue
        if 'SUMMARY REPORT' in t and 'SUMMARY OF FORM 1A' in t:
            summary_1b += [(p, n, a) for n, a in parse_1b(t)]
            continue
        if 'COST REPORT' not in t:
            skipped.append({'page_number': p, 'reason': 'not_form_1A_or_1B (cover/FAM-27)'})
            continue
        r = parse_1a(t)
        admin = r['subject_name'].upper().startswith('ADMINISTRATIVE')
        flags = ['staff_roles_not_identified_prosecutor_only_hours_unavailable']
        if admin:
            flags.append('administrative_form_case_fields_may_be_inapplicable')
        if not r['county_case_number']:
            flags.append('county_case_number_missing_or_unreadable')
        if not r['criminal_charge_code']:
            flags.append('criminal_charge_code_missing_or_unreadable')
        flags += r['flags']
        rows.append({
            'county': 'Monterey', 'report_id': f'{rid}-p{p:04d}-f1', 'source_file': source_file,
            'page_number': p, 'county_case_number': r['county_case_number'] or None,
            'start_date': iso(r['start_date']) if r['start_date'] else None,
            'end_date': iso(r['end_date']) if r['end_date'] else None, 'date': None,
            'date_type': 'costs_incurred_range' if r['start_date'] else None,
            'total_claimed_amount': f"{r['line19']:.2f}" if r['line19'] is not None else None,
            'criminal_charge_code': r['criminal_charge_code'] or None,
            'da_hours': f"{sum(i['hours'] for i in r['items']):.2f}",
            'source_pdf': f'{args.source_dir}/{pdf.name}', 'searchable_pdf': f'{args.source_dir}/{pdf.name}',
            'page_end': p, 'form_index': 1,
            'row_type': 'administrative_claim_form' if admin else 'claim_form_1A',
            'include_in_claim_totals': True, 'amount_type': 'claimed_reimbursement', 'amount_unit': 'USD',
            'total_method': 'printed_line_19', 'da_hours_scope': 'all_named_DA_office_staff_roles_unspecified',
            'da_hours_method': 'sum_explicit_hours_on_named_DA_office_staff_rows',
            'text_method': 'verified_native_text', 'quality_flags': ';'.join(flags)})
        details.append({'page_number': p, 'subject_name': r['subject_name'],
                        'subject_cdcr_number': r['subject_cdcr_number'], 'prison': r['prison'],
                        'county_case_number': r['county_case_number'], 'criminal_charge_code': r['criminal_charge_code'],
                        'line12': r['line12'], 'line14': r['line14'], 'line19': r['line19'],
                        'n_items': len(r['items']), 'flags': ';'.join(r['flags'])})
        items_out += [{'page_number': p, **i} for i in r['items']]

    df = pd.DataFrame(rows, columns=COLUMNS)
    df.to_csv(args.out, index=False)
    pd.DataFrame(details).to_csv(review / 'page_details.csv', index=False)
    pd.DataFrame(items_out).to_csv(review / 'line_items.csv', index=False)
    pd.DataFrame(skipped).to_csv(review / 'skipped_pages.csv', index=False)
    b = pd.DataFrame(summary_1b, columns=['page_number', 'subject_name', 'amount'])
    b.to_csv(review / 'summary_1b.csv', index=False)

    total_1a = round(pd.to_numeric(df.total_claimed_amount).sum(), 2)
    total_1b = round(b.amount.sum(), 2)
    a_amts = Counter(round(x, 2) for x in pd.to_numeric(df.total_claimed_amount))
    b_amts = Counter(round(x, 2) for x in b.amount)
    print(f'1A pages extracted: {len(df)}  (skipped pages: {len(skipped)})')
    print(f'1B summary rows:    {len(b)}')
    print(f'Sum of 1A line 19:  {total_1a:,.2f}')
    print(f'Sum of 1B rows:     {total_1b:,.2f}')
    if args.expected_total is not None:
        print(f'Expected total:     {args.expected_total:,.2f}  diff vs 1A: {total_1a - args.expected_total:+.2f}')
    print('1A amounts not on 1B:', dict(a_amts - b_amts))
    print('1B amounts not on 1A:', dict(b_amts - a_amts))
    flagged = df[df.quality_flags.str.contains('unparsed|_ne_|missing|not_found')]
    flagged[['page_number', 'county_case_number', 'total_claimed_amount', 'quality_flags']].to_csv(
        review / 'flagged_pages.csv', index=False)
    print(f'Pages with review flags: {len(flagged)} -> {review / "flagged_pages.csv"}')


if __name__ == '__main__':
    main()
