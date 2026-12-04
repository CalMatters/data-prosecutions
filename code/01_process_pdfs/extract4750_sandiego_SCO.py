#!/usr/bin/env python3
"""Extract San Diego Form 1A claims (SCO copies, Form 1A revised 01/23).

Input: OCR'd PDFs from ocr_county_folder.py (one per SCO claim period).
Output: one row per Form 1A page, plus a review log and a 1B reconciliation.

    python extract4750_sandiego_SCO.py \
        --pdfs OCR_scanned/SanDiego_*_scanned_v2.pdf \
        --out ../../data/data-extracts/data-extracts-reports/sandiego_priority_claims.csv \
        --review-dir OCR_scanned

Why a separate script: extract4750_from_county_1A.py is calibrated to Amador's
Form 1A (revised 04/16) geometry and job titles. San Diego's DA (Word-style) and
PD (Excel-style) forms use the 01/23 revision with different titles, so this
script parses the OCR text line-by-line, using word x-positions only to split
the two header columns. The original San Diego extractor
(extract_priority_san_diego.py) no longer exists; its surviving tests define
the conventions followed here:
  * da_hours = prosecutor hours only (Deputy/District Attorney rows); excludes
    DA investigators, legal secretaries and administrative/claim-prep staff;
  * DA forms only: Public Defender forms in the same SCO claim are dropped
    (listed in the page-type inventory as form_1a_dropped_Public Defender);
  * cover (FAM-27), Form 1B summaries, activity logs and invoices are not cases;
  * dates are ISO (YYYY-MM-DD); values are never imputed - problems are flagged.
  * subject_name / subject_cdcr_number are unredacted in the SCO copies and kept,
    as in Amador's claims; 02_01 uses the CDCR number to drop reprinted forms.

report_id = '<source pdf stem>_p<page>' (source stem excludes the OCR suffix).
"""

import argparse
import re
import sys
from collections import Counter, defaultdict
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path

import pandas as pd
import pdfplumber

sys.path.insert(0, str(Path(__file__).resolve().parent))
from extract4750_from_county_1A import word_lines  # noqa: E402

COUNTY = 'San Diego'
OCR_SUFFIX = '_scanned_v2'
OUT_COLUMNS = ['county', 'report_id', 'source_file', 'page_number', 'department',
               'county_case_number', 'subject_name', 'subject_cdcr_number', 'start_date', 'end_date', 'date_range',
               'total_claimed_amount', 'criminal_charge_code', 'da_hours', 'case_status',
               'is_repeat', 'duplicate_of', 'include_in_claim_totals', 'quality_flags']

AMOUNT = re.compile(r'^\$?(\d{1,3}(?:,\d{3})+|\d+)\.(\d{2})$')
AMOUNT_DOT_THOUSANDS = re.compile(r'^\$?(\d{1,3})\.(\d{3})\.(\d{2})$')
NUM = re.compile(r'^\$?\d[\d,]*(?:\.\d+)?$')


def norm(text):
    return re.sub(r'[^A-Z0-9]', '', text.upper())


def line_text(line):
    return ' '.join(w['text'] for w in line)


def parse_amount(token, flags, field):
    """Parse a printed money amount; never guess. Flag any normalization."""
    if token is None:
        return None
    raw = token.strip().strip('|_:;')
    if raw in {'', '-', '—', '–'}:
        return 0.0
    m = AMOUNT.match(raw)
    if m:
        return float(m.group(1).replace(',', '') + '.' + m.group(2))
    m = AMOUNT_DOT_THOUSANDS.match(raw)
    if m:
        flags.append(f'{field}:OCR_thousands_period_normalized_review')
        return float(f'{m.group(1)}{m.group(2)}.{m.group(3)}')
    flags.append(f'{field}:unreadable_amount[{raw}]')
    return None


def last_amount_token(line):
    """Return the right-most token that looks like an amount (or None)."""
    for w in reversed(line):
        t = w['text'].strip('|_:;')
        if AMOUNT.match(t) or AMOUNT_DOT_THOUSANDS.match(t):
            return t
    return None


def recover_slash_as_one(text):
    """'4111/2025' -> 2025-04-11; '11112025' -> 2025-01-01 (slash OCR'd as '1').

    Try every way of reading one or two '1' characters as the missing
    separator(s). Accept only if exactly ONE reading is a valid date within
    the claim years (2024-2025); otherwise leave it unparsed for review.
    """
    m = re.fullmatch(r'([\d/]+?)/?(20\d{2})', text)
    if not m:
        return None
    head, year = m.group(1), int(m.group(2))
    if not 2024 <= year <= 2025:
        return None
    if not text[:-4].endswith('/'):
        # The separator before the year was itself read as '1'.
        if not head.endswith('1'):
            return None
        head = head[:-1]
    found = set()
    candidates = [head.replace('/', '|')]
    for c in candidates:
        ones = [i for i, ch in enumerate(c) if ch == '1']
        for i in ones + [None]:
            for j in ones + [None]:
                chars = list(c)
                for k in (i, j):
                    if k is not None:
                        chars[k] = '|'
                parts = ''.join(chars).split('|')
                if len(parts) == 2 and all(re.fullmatch(r'\d{1,2}', x) for x in parts):
                    try:
                        found.add(date(year, int(parts[0]), int(parts[1])).isoformat())
                    except ValueError:
                        pass
    return found.pop() if len(found) == 1 else None


def iso(text, flags, field):
    if not text:
        flags.append(f'{field}:missing')
        return None
    m = re.fullmatch(r'(\d{1,2})\s*[/.-]\s*(\d{1,2})\s*[/.-]\s*(\d{4}|\d{2})', text.strip())
    if not m:
        recovered = recover_slash_as_one(text.strip())
        if recovered:
            flags.append(f'{field}:OCR_slash_read_as_1_recovered[{text}]')
            return recovered
        flags.append(f'{field}:unparsed[{text}]')
        return None
    mo, dy, yr = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if yr < 100:
        yr += 2000
        flags.append(f'{field}:two_digit_year_expanded')
    try:
        return date(yr, mo, dy).isoformat()
    except ValueError:
        flags.append(f'{field}:invalid_date[{text}]')
        return None


# --------------------------------------------------------------------------
# Page classification


def classify(text):
    up = text.upper()
    if 'STATEMENT OF COSTS' in up:
        return 'cover_fam27'
    if 'SUMMARY OF FORM 1A' in up or 'SUMMARY REPORT' in up:
        return 'summary_1b'
    if 'COST' in up and 'REPORT' in up and 'TOTAL CLAIMED AMOUNT' in up:
        return 'form_1a'
    if 'HABEAS CORPUS REIMBURSEMENT' in up:
        return 'activity_log'
    # Continuation page of a 1B list: mostly "NN. |Name PC4750 amount" lines.
    entries = re.findall(r'^\s*\d+\s*[._]*\s*\|?.*PC\s*4750\S*\s+\$?\s*[\d.,]+(?:\s\d{2})?\s*$', text, re.M)
    if len(entries) >= 3:
        return 'summary_1b'
    return 'attachment'


# --------------------------------------------------------------------------
# Form 1A


HEADER_LABELS = [  # (key, left-label normalized fragment, right-label fragments)
    ('name', 'SUBJECTSNAME', ('06', 'COMPLETION')),
    ('cdcr', 'CDCRNUMBER', ('07', 'INCLUSIVE')),
    ('case', 'COUNTYCASENUMBER', ('08', 'REIMBURSABLE')),
    ('inst', 'NAMEOFINSTITUTION', ('09', 'CRIMINAL', 'CNMINAL', 'CRIMINAI')),
]


def find_line(lines, fragment, start=0, threshold=0.85):
    """Index of the first line (from start) containing a normalized fragment."""
    for i in range(start, len(lines)):
        if fragment in norm(line_text(lines[i])):
            return i
    # Fuzzy fallback against sliding windows of the normalized line.
    best = (0, None)
    for i in range(start, len(lines)):
        n = norm(line_text(lines[i]))
        for j in range(0, max(1, len(n) - len(fragment) + 1)):
            s = SequenceMatcher(None, fragment, n[j:j + len(fragment)]).ratio()
            if s > best[0]:
                best = (s, i)
    return best[1] if best[0] >= threshold else None


def right_label_x(line, fragments):
    for w in line:
        t = norm(w['text'])
        if t in {'06', '07', '08', '09'} and t in fragments:
            return w['x0']
    for w in line:
        if any(f in norm(w['text']) for f in fragments if not f.isdigit()):
            return w['x0'] - 25  # label word follows its "(0N)" prefix
    return None


def split_block(lines, mid):
    left, right = [], []
    for line in lines:
        lw = [w for w in line if (w['x0'] + w['x1']) / 2 < mid]
        rw = [w for w in line if (w['x0'] + w['x1']) / 2 >= mid]
        if lw:
            left.append(line_text(lw))
        if rw:
            right.append(line_text(rw))
    return ' '.join(left).strip(), ' '.join(right).strip()


def clean_value(v):
    return re.sub(r'^[|_:;.\s]+|[|_:;\s]+$', '', v or '').strip() or None


def fix_ocr_chars(value, flags, field, dollar_is_s=False):
    """Narrow, flagged character repairs only (identifiers never contain these).

    Case numbers: OCR renders the letter S as '$' ('$CD237678' -> SCD237678,
    'C$333763' -> CS333763) and sometimes as '$S' ('$SCE236551' -> SCE236551).
    Non-ASCII glyphs ('C\u20acS334270', 'Pc\u00e96\u00e99') are dropped and a
    lowercase 'Pc' prefix is upper-cased. Anything else is left as OCR'd.
    """
    new = value
    if dollar_is_s and '$' in new:
        new = new.replace('$S', 'S').replace('$', 'S')
        flags.append(f'{field}:OCR_dollar_to_S_review[{value}]')
    stripped = ''.join(ch for ch in new if ord(ch) < 128)
    if stripped != new:
        flags.append(f'{field}:non_ascii_OCR_removed_review[{value}]')
        new = re.sub(r'^Pc(?=\d)', 'PC', stripped)
    return new


# Prosecutor rows: "Dep District Attorney III", "Dep District Attomey V" (OCR),
# "Dep District AttorneIIyI" (OCR). Excluded: DA investigators ("Dist Attorney
# Invest II"), legal secretaries, administrative analysts (claim preparation).
PROSECUTOR = re.compile(r'\batt[o0]|deputy\s+district|dep\.?\s+district', re.I)
NOT_PROSECUTOR = re.compile(r'inv|secr|analyst|clerk|paralegal|legal', re.I)
HOURS = re.compile(r'^\d{1,3}(?:\.\d{1,2})?$')
RATE_OR_PAY = re.compile(r'^\d{1,3}(?:,\d{3})*\.\d{2}$')


def parse_table(lines, start, end, flags):
    """Return list of (title, hours, rate, salary) for each job row.

    Read LEADING numbers after the title: hours, hourly rate, salaries. Later
    cells (fringe, total) are not needed and are where OCR damage (e.g.
    "$,252.20") most often appears. hours x rate = salaries validates hours.
    """
    rows = []
    for line in lines[start:end]:
        toks = [re.sub(r'^(\d+):(\d{2})$', r'\1.\2', w['text'].strip('|_[]')) for w in line]
        first = next((i for i, t in enumerate(toks) if HOURS.match(t) or RATE_OR_PAY.match(t)), None)
        title = ' '.join(toks[:first] if first is not None else toks)
        if not re.search(r'[A-Za-z]{3,}', title):
            continue
        if re.search(r'classification|reimbursable|benefits|worked|salar|hourly|total|activity', title, re.I):
            continue  # table header lines
        nums = toks[first:first + 3] if first is not None else []
        if (len(nums) < 3 or not HOURS.match(nums[0]) or not RATE_OR_PAY.match(nums[1])):
            flags.append(f'da_hours:unparsed_job_row[{line_text(line)}]')
            rows.append((title, None, None, None))
            continue
        h, rate = float(nums[0]), float(nums[1])
        sal = float(nums[2].replace(',', '')) if RATE_OR_PAY.match(nums[2]) else None
        if sal is None or abs(h * rate - sal) > 0.02 + 0.005 * sal:
            flags.append(f'da_hours:hours_x_rate_ne_salary_review[{h}x{rate} vs {nums[2]}]')
        rows.append((title, h, rate, sal))
    return rows


def parse_form_1a(page, flags):
    words = page.extract_words(keep_blank_chars=False, use_text_flow=False)
    lines = word_lines(words, 3)
    text = '\n'.join(line_text(l) for l in lines)
    rec = {}

    dept_i = find_line(lines, 'DEPARTMENT')
    dept_txt = line_text(lines[dept_i + 1]) if dept_i is not None and dept_i + 1 < len(lines) else ''
    if re.search(r'public\s+defender', dept_txt + text[:600], re.I):
        rec['department'] = 'Public Defender'
    elif re.search(r'district\s+attorney', dept_txt, re.I):
        rec['department'] = 'District Attorney'
    else:
        rec['department'] = None
        flags.append(f'department:unrecognized[{dept_txt}]')

    idx = {}
    for key, frag, _ in HEADER_LABELS:
        idx[key] = find_line(lines, frag, start=(dept_i or 0))
    end_i = find_line(lines, 'REIMBURSABLEACTIVITIES', start=idx['inst'] or 0)
    if any(v is None for v in idx.values()) or end_i is None:
        missing = [k for k, v in idx.items() if v is None] + ([] if end_i is not None else ['activities'])
        raise ValueError(f'header labels not found: {missing}')
    order = [idx['name'], idx['cdcr'], idx['case'], idx['inst'], end_i]
    if order != sorted(order):
        raise ValueError(f'header labels out of order: {order}')

    mids = [right_label_x(lines[idx[k]], frags) for k, _, frags in HEADER_LABELS]
    known = [m for m in mids if m is not None]
    if not known:
        raise ValueError('cannot locate right header column')
    blocks = {}
    for n, (key, _, _) in enumerate(HEADER_LABELS):
        mid = mids[n] if mids[n] is not None else sorted(known)[len(known) // 2]
        blocks[key] = split_block(lines[order[n] + 1:order[n + 1]], mid)

    rec['case_status'] = clean_value(blocks['name'][1])
    case = clean_value(blocks['case'][0])
    if case and re.fullmatch(r'N\s*/?\s*A', case, re.I):
        flags.append('county_case_number:printed_NA')
        case = None
    elif case is None:
        flags.append('county_case_number:missing')
    else:
        case = fix_ocr_chars(case, flags, 'county_case_number', dollar_is_s=True)
    rec['county_case_number'] = case
    charge = clean_value(blocks['inst'][1])
    rec['criminal_charge_code'] = fix_ocr_chars(charge, flags, 'criminal_charge_code') if charge else None
    if rec['criminal_charge_code'] is None:
        flags.append('criminal_charge_code:missing')
    # Internal reconciliation keys (not written to the claims CSV).
    rec['_subject'] = clean_value(blocks['name'][0])
    rec['_cdcr'] = clean_value(blocks['cdcr'][0])

    dates = blocks['cdcr'][1]
    fm = re.search(r'From\W*([\d/.\-\s]{6,12}?)\s*(?:To\b|$)', dates, re.I)
    tm = re.search(r'To\W*([\d/.\-\s]{6,12})\s*$', dates, re.I)
    rec['start_date'] = iso(fm.group(1).strip() if fm else None, flags, 'start_date')
    rec['end_date'] = iso(tm.group(1).strip() if tm else None, flags, 'end_date')
    if rec['start_date'] and rec['end_date'] and rec['start_date'] > rec['end_date']:
        flags.append('date_range:start_after_end_review')
    rec['date_range'] = (f"{int(rec['start_date'][5:7])}/{rec['start_date'][:4]} - "
                         f"{int(rec['end_date'][5:7])}/{rec['end_date'][:4]}"
                         if rec['start_date'] and rec['end_date'] else None)

    # Totals and the form's own arithmetic: (12) + (14) + (18) = (19).
    def line_amount(fragment, field, start, blank_zero=False):
        i = find_line(lines, fragment, start=start, threshold=0.9)
        if i is None:  # scrambled label ("Total Salarieansd Benefits"): use its line number
            num = {'TOTALSALARIESANDBENEFITS': '12', 'TOTALINDIRECTCOSTS': '14',
                   'TOTALDIRECTCHARGES': '18', 'TOTALCLAIMEDAMOUNT': '19'}[fragment]
            i = next((k for k in range(start, len(lines))
                      if norm(line_text(lines[k])).startswith(num + 'TOTAL')), None)
        if i is None:
            if not blank_zero:
                flags.append(f'{field}:label_missing')
            return None, None
        tok = last_amount_token(lines[i])
        if tok is None:
            return (0.0 if blank_zero else None), i
        return parse_amount(tok, flags, field), i

    sal_i = find_line(lines, 'TOTALSALARIES', start=end_i + 1)
    # The (11) line is the first "Total Salaries" line that is not "and Benefits"
    # and that appears after the job rows; skip the column header line.
    while sal_i is not None and ('ANDBENEFITS' in norm(line_text(lines[sal_i]))
                                 or not norm(line_text(lines[sal_i])).startswith(('11', 'TOTALSAL'))):
        nxt = find_line(lines, 'TOTALSALARIES', start=sal_i + 1)
        sal_i = nxt if nxt != sal_i else None
    tsb, tsb_i = line_amount('TOTALSALARIESANDBENEFITS', 'total_salaries_benefits', end_i)
    ind, _ = line_amount('TOTALINDIRECTCOSTS', 'total_indirect_costs', end_i)
    direct, _ = line_amount('TOTALDIRECTCHARGES', 'total_direct_charges', end_i, blank_zero=True)
    total, _ = line_amount('TOTALCLAIMEDAMOUNT', 'total_claimed_amount', end_i)
    rec['total_claimed_amount'] = total
    if total is None:
        flags.append('total_claimed_amount:missing')
    elif None not in (tsb, ind, direct) and abs((tsb + ind + direct) - total) > 0.05:
        flags.append(f'total_claimed_amount:form_arithmetic_mismatch[{tsb}+{ind}+{direct}!={total}]')

    # Job table.
    # The "(10) Job Classifications" header OCRs poorly on some scans; anchor on
    # the last activity-legend line ("(I) Release/Retain ... (Detainer)").
    hdr_i = find_line(lines, 'DETAINER', start=end_i)
    hdr_i = hdr_i + 1 if hdr_i is not None else find_line(lines, 'JOBCLASSIFICATIONS', start=end_i)
    table_end = sal_i if sal_i is not None else tsb_i
    if rec['department'] != 'District Attorney':
        rows = []  # PD forms: da_hours not applicable, no table needed
    elif hdr_i is None or table_end is None or table_end <= hdr_i:
        flags.append('da_hours:table_bounds_not_found')
        rows = []
    else:
        rows = parse_table(lines, hdr_i, table_end, flags)
    if rec['department'] == 'District Attorney':
        pros = [r for r in rows if PROSECUTOR.search(r[0]) and not NOT_PROSECUTOR.search(r[0])]
        unknown = [r for r in rows if r[1] is None and not NOT_PROSECUTOR.search(r[0])]
        if not rows or any(r[1] is None for r in pros) or unknown:
            rec['da_hours'] = None
            flags.append('da_hours:incomplete_table_review')
        else:
            rec['da_hours'] = round(sum(r[1] for r in pros), 2)
            if not pros:
                flags.append('da_hours:no_prosecutor_rows')
        # Salary column should sum to line (11).
        if sal_i is not None and rows and all(r[3] is not None for r in rows) and len(rows) > 0:
            tok = last_amount_token(lines[sal_i])
            printed = parse_amount(tok, [], 'x') if tok else None
            if printed is not None and abs(sum(r[3] for r in rows) - printed) > 0.05:
                flags.append(f'da_hours:salary_rows_ne_line11[{round(sum(r[3] for r in rows), 2)}!={printed}]')
    else:
        rec['da_hours'] = None
        flags.append('da_hours:not_applicable_public_defender')
    return rec


# --------------------------------------------------------------------------
# Form 1B


def parse_1b(text):
    """Return (department, entries[(name, amount)], printed_total)."""
    dept = 'Public Defender' if re.search(r'public\s+defender', text, re.I) else (
        'District Attorney' if re.search(r'district\s+attorney', text, re.I) else None)
    entries = []
    for m in re.finditer(r'^\s*\d+\s*[._]*\s*[|\[]?\s*(.+?)[\s|\]\[]+PC\s*4750\S*\s+\$?\s*([\d.,]+(?:\s\d{2})?)\s*$', text, re.M):
        flags = []
        amt = parse_amount(re.sub(r'\s(\d{2})$', r'.\1', m.group(2)).replace('..', '.'), flags, 'x')
        entries.append((m.group(1).strip(), amt))
    total = None
    m = re.search(r'\(05\)\s*Total.*?\s\$?\s*([\d.,]+\.\d{2})\s*$', text, re.M | re.I)
    if m is None:  # total printed on the line after the (05) label
        m = re.search(r'\(05\)\s*Total[^\n]*\n\s*\$?\s*([\d.,]+\.\d{2})\s*$', text, re.M | re.I)
    if m:
        total = parse_amount(m.group(1), [], 'x')
    return dept, entries, total


# --------------------------------------------------------------------------


def source_stem(path):
    stem = Path(path).stem.strip()  # e.g. ' San Diego _July_...' has a leading space
    return stem[:-len(OCR_SUFFIX)] if stem.endswith(OCR_SUFFIX) else stem


def process(pdf_paths):
    rows, review, summaries, pages = [], [], [], []
    for path in pdf_paths:
        stem = source_stem(path)
        current_1b = None
        with pdfplumber.open(path) as pdf:
            for n, page in enumerate(pdf.pages, 1):
                text = page.extract_text() or ''
                kind = classify(text)
                pages.append(dict(source_file=stem + '.pdf', page_number=n, page_type=kind))
                if kind == 'summary_1b':
                    dept, entries, total = parse_1b(text)
                    if dept is None and current_1b is not None:  # continuation page
                        current_1b['entries'] += entries
                        current_1b['printed_total'] = current_1b['printed_total'] or total
                    else:
                        current_1b = dict(source_file=stem + '.pdf', page_number=n, department=dept,
                                          entries=entries, printed_total=total)
                        summaries.append(current_1b)
                    continue
                if kind != 'form_1a':
                    continue
                flags = []
                try:
                    rec = parse_form_1a(page, flags)
                except Exception as exc:  # keep the page visible for manual entry
                    rec = dict(department=None)
                    flags.append(f'page:extraction_failed[{exc}]')
                rec.update(county=COUNTY, report_id=f'{stem}_p{n}', source_file=stem + '.pdf',
                           page_number=n, _flags=flags)
                rows.append(rec)
                page.flush_cache()

    # Exact repeats within a source file (e.g. a 1A re-attached as backup).
    seen = {}
    for r in rows:
        key = (r['source_file'], r.get('department'), r.get('_cdcr'), r.get('county_case_number'),
               r.get('start_date'), r.get('end_date'), r.get('total_claimed_amount'),
               r.get('criminal_charge_code'), r.get('da_hours'))
        if r.get('total_claimed_amount') is not None and key in seen:
            r['is_repeat'], r['duplicate_of'], r['include_in_claim_totals'] = True, seen[key], False
            r['_flags'].append('exact_repeat_of_earlier_page')
        else:
            seen.setdefault(key, r['report_id'])
            r['is_repeat'], r['duplicate_of'], r['include_in_claim_totals'] = False, None, True
    for r in rows:
        r['quality_flags'] = ';'.join(r['_flags']) or None
        for f in r['_flags']:
            field, _, issue = f.partition(':')
            review.append(dict(report_id=r['report_id'], field=field, issue=issue))
    return rows, review, summaries, pages


def reconcile(rows, summaries):
    """Compare each 1B list (names + amounts) to the extracted 1A pages."""
    out, detail = [], []
    by = defaultdict(list)
    for r in rows:
        if r.get('include_in_claim_totals'):
            by[(r['source_file'], r.get('department'))].append(r)
    for s in summaries:
        forms = by[(s['source_file'], s['department'])]
        f_amounts = Counter(round(r['total_claimed_amount'], 2) for r in forms
                            if r.get('total_claimed_amount') is not None)
        b_amounts = Counter(round(a, 2) for _, a in s['entries'] if a is not None)
        only_1b = b_amounts - f_amounts
        only_1a = f_amounts - b_amounts
        out.append(dict(source_file=s['source_file'], department=s['department'],
                        n_1b_entries=len(s['entries']), n_1a_pages=len(forms),
                        sum_1b_entries=round(sum(a for _, a in s['entries'] if a), 2),
                        printed_1b_total=s['printed_total'],
                        sum_1a_totals=round(sum(f_amounts.elements()), 2),
                        n_1a_missing_total=sum(r.get('total_claimed_amount') is None for r in forms),
                        amounts_only_in_1b=dict(only_1b) or None,
                        amounts_only_in_1a=dict(only_1a) or None))
        # Name-level: does each 1B name have a 1A with that amount?
        for name, amt in s['entries']:
            hits = [r['report_id'] for r in forms if r.get('total_claimed_amount') == amt
                    and r.get('_subject') and SequenceMatcher(
                        None, norm(name), norm(r['_subject'])).ratio() > 0.7]
            if not hits:
                detail.append(dict(source_file=s['source_file'], department=s['department'],
                                   issue='1b_entry_without_matching_1a', amount=amt))
    return pd.DataFrame(out), pd.DataFrame(detail)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--pdfs', nargs='+', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--review-dir', required=True)
    args = ap.parse_args()
    rows, review, summaries, pages = process(sorted(args.pdfs))
    # DA only: Public Defender forms (filed in the same SCO claim) are dropped
    # from the claims CSV; they are still logged in the page-type inventory.
    for r in rows:
        if r.get('department') != 'District Attorney':
            pages.append(dict(source_file=r['source_file'], page_number=r['page_number'],
                              page_type=f"form_1a_dropped_{r.get('department') or 'unknown'}"))
    rows = [r for r in rows if r.get('department') == 'District Attorney']
    review = [x for x in review if any(x['report_id'] == r['report_id'] for r in rows)]
    summaries = [x for x in summaries if x['department'] == 'District Attorney']
    df = pd.DataFrame(rows)
    df['subject_name'], df['subject_cdcr_number'] = df['_subject'], df['_cdcr']
    df[OUT_COLUMNS].to_csv(args.out, index=False)
    rd = Path(args.review_dir)
    rd.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(review, columns=['report_id', 'field', 'issue']).to_csv(rd / 'sandiego_SCO_review.csv', index=False)
    pd.DataFrame(pages).to_csv(rd / 'sandiego_SCO_page_types.csv', index=False)
    recon, detail = reconcile(rows, summaries)
    recon.to_csv(rd / 'sandiego_SCO_1b_reconciliation.csv', index=False)
    detail.to_csv(rd / 'sandiego_SCO_1b_unmatched.csv', index=False)
    print(f'Wrote {len(df)} Form 1A rows to {args.out}')
    print(df.groupby(['source_file', 'department'], dropna=False).size().to_string())
    print(recon.to_string())


if __name__ == '__main__':
    main()
