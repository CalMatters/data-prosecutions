#!/usr/bin/env python3
"""Extract the Amador Form 1A layout from existing OCR word coordinates.

Python (keeps input order/index and additional analysis columns)::

    candidate, changes, review = reextract_dataframe(df, ocr_folder, county='Amador')

CLI, including a mix of complete and incomplete reports::

    python extract4750_from_county_1A.py --input-csv Amador_2025_OCR_Mislabels.csv \\
        --pdf-folder '4750 Transcriptions/Amador/OCR_scanned' --county Amador \\
        --out-dir candidate_output

The CSV mode writes separate *_reextracted.csv, *_changes.csv and *_review.csv
files. It does not overwrite its input. Existing --pdf and --folder modes remain
available. Coordinates are PDF points, not raster pixels. No new OCR is run.

Calibration: Amador's Form 1A (revised 04/16). The form's position and scale are
inferred from its two header columns, independently of the PDF page width.
Unsupported layouts fail visibly instead of producing an apparently empty table.
"""

import argparse
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path
import re

import pandas as pd
import pdfplumber

# Historical column thresholds on the approximately 54..551-point Amador form.
# Convert these to the detected form's origin/scale before assigning words.
DEFAULT_COL_X = {
    'reimbursable_code': 183.6,
    'hours_worked': 257.76,
    'hourly_rate': 316.8,
    'total_sal_benefits': 486.96,
}
ROLES = ['District Attorney', 'Chief Assistant D.A.', 'Deputy D.A.',
         'D.A. Investigator', 'Legal Secretary', 'Sr. Admin. Analyst',
         'Chief D.A. Investigator']
KEY_FIELDS = ['county_case_number', 'subject_cdcr_number', 'prison',
              'criminal_charge_code', 'subject_name', 'county',
              'total_claimed_amount', 'start_date', 'end_date']


def extract_inclusive_dates(text):
    """Read each labeled date independently, preserving its OCR formatting.

    Do not assign the first available date to FROM: a missing start date must
    not cause the TO date to become the start date. Keep two/four-digit years
    and the source separators rather than deriving month/year or reformatting.
    """
    result = {'start_date': None, 'end_date': None}
    date = r'\d{1,2}\s*[/.-]\s*\d{1,2}\s*[/.-]\s*(?:\d{4}|\d{2})(?!\d)'
    for label, field in [('FROM', 'start_date'), ('TO', 'end_date')]:
        match = re.search(r'\b' + label + r'\s*[:;]?\s*(' + date + r')', text, re.I)
        if match:
            result[field] = match.group(1)
    return result


class ExtractionError(ValueError):
    """A page cannot be interpreted safely using the supported Form 1A layout."""


def normalized(text):
    # Normalize labels, not field values: never remove punctuation from charges.
    return re.sub(r'[^A-Z0-9]', '', text.upper())


def word_lines(words, tolerance=3):
    """Group by vertical center, then sort left-to-right within each line.

    Addresses missing anchors: pdfplumber reconstructs words from the OCR layer
    even where Natural PDF exposes a sloped label as separate text elements.
    Compare each word to the line's mean center, not the previous word, so a
    chain of small offsets cannot merge two unrelated lines.
    """
    lines = []
    for w in sorted(words, key=lambda w: (w['top'] + w['bottom']) / 2):
        center = (w['top'] + w['bottom']) / 2
        if lines and abs(center - sum((v['top'] + v['bottom']) / 2
                                     for v in lines[-1]) / len(lines[-1])) <= tolerance:
            lines[-1].append(w)
        else:
            lines.append([w])
    return [sorted(line, key=lambda w: w['x0']) for line in lines]


def bbox(words):
    return (min(w['x0'] for w in words), min(w['top'] for w in words),
            max(w['x1'] for w in words), max(w['bottom'] for w in words))


def read_number(text, issues=None, field='number', blank_zero=False):
    """Accept a single well-formed number, not arbitrary OCR substitutions.

    Addresses total NaNs caused by border punctuation (e.g. '173.76 |').
    A decimal comma is recoverable with a review note; § is NOT changed to 5.
    Internal junk, multiple amounts and ambiguous separators stay missing.
    """
    raw = (text or '').strip()
    clean = raw.strip(' |:_$')
    if not clean or clean in {'-', '—', '–'}:
        return 0.0 if blank_zero else None
    if re.fullmatch(r'\d+,\d{2}', clean):
        clean = clean.replace(',', '.')
        if issues is not None:
            issues.append({'field': field, 'issue': 'decimal_comma_normalized', 'raw': raw})
    if not re.fullmatch(r'(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?', clean):
        if issues is not None:
            issues.append({'field': field, 'issue': 'unreadable_number', 'raw': raw})
        return None
    if clean != raw and issues is not None and ',' not in raw:
        issues.append({'field': field, 'issue': 'numeric_border_noise_removed', 'raw': raw})
    return float(clean.replace(',', ''))


class FormPage:
    """One OCR word list shared by header and table parsing (no repeated opens)."""

    def __init__(self, page=None, *, words=None):
        self.page = page  # Needed only for the raster table-border fallback.
        self.words = page.extract_words() if words is None else words
        self.issues = []
        # Bootstrap only the header region. These labels locate the *form*;
        # the page width is deliberately absent from all subsequent crops.
        left = self.anchor('COUNTY CASE NUMBER', (0, 100, 700, 280), include_prefix=False)
        right = self.anchor('COMPLETION DATE OF CASE', (0, 100, 900, 260), include_prefix=False)
        if left is None or right is None:
            raise ExtractionError('Cannot locate the two Form 1A header columns')
        self.scale = (right[0] - left[0]) / 248.64
        if not 0.75 <= self.scale <= 1.3:
            raise ExtractionError('Unsupported Form 1A header spacing')
        # Infer both origins from the label WORDS, even if just one numbered
        # prefix was lost to OCR. Mixing a numbered origin on one side with a
        # word origin on the other would distort the inferred form scale.
        self.left = left[0] - 16.32 * self.scale
        self.mid = right[0] - 16.32 * self.scale
        self.right = self.mid + (self.mid - self.left)
        self.header_y = right[1]
        # Do not confuse a Form 1B/cover with a case report just because it
        # mentions Penal Code 4750. Require a case-specific field as well.
        if self.anchor('NAME OF INSTITUTION', self.box(0, 45, 0.5, 85)) is None:
            raise ExtractionError('Not a supported Form 1A page (institution label missing)')

    def box(self, x_fraction, y_offset, end_fraction, end_offset):
        width = self.right - self.left
        return (self.left + x_fraction * width, self.header_y + y_offset * self.scale,
                self.left + end_fraction * width, self.header_y + end_offset * self.scale)

    def region_words(self, region):
        x0, top, x1, bottom = region
        # Center inclusion avoids dropping letters whose bounding boxes just
        # cross a crop boundary. Header value areas include the full form cell.
        return [w for w in self.words if x0 <= (w['x0'] + w['x1']) / 2 < x1
                and top <= (w['top'] + w['bottom']) / 2 < bottom]

    def text(self, region):
        return '\n'.join(' '.join(w['text'] for w in line)
                         for line in word_lines(self.region_words(region), 3 * getattr(self, 'scale', 1)))

    def anchor(self, phrase, region, include_prefix=True):
        """Match a word sequence ONLY within the expected spatial region.

        Addresses unmatched labels and false fuzzy matches. Match the label's
        words rather than trusting its OCR-damaged '(19)' prefix. A high score
        threshold prevents TOTAL DIRECT CHARGES matching TOTAL CLAIMED AMOUNT.
        Include an adjacent numbered prefix in the returned geometry when it
        exists, but do not require that prefix to have been OCR'd perfectly.
        """
        target = normalized(phrase)
        candidates = []
        for line in word_lines(self.region_words(region), 3 * getattr(self, 'scale', 1)):
            for i in range(len(line)):
                for j in range(i + 1, min(len(line), i + len(phrase.split()) + 3) + 1):
                    token = normalized(' '.join(w['text'] for w in line[i:j]))
                    score = SequenceMatcher(None, target, token).ratio()
                    if score < 0.9:
                        continue
                    chosen = line[i:j]
                    # All Amador header labels have a numbered prefix. When
                    # present, this puts left/right labels at the cell origin.
                    if include_prefix and i and re.fullmatch(r'[({\[]?\d{1,2}[)}\]]?', line[i-1]['text']):
                        chosen = line[i-1:j]
                    candidates.append((score, bbox(chosen)))
        if not candidates:
            return None
        return max(candidates, key=lambda pair: pair[0])[1]

    def label(self, phrase, region, field, fallback_y=None):
        anchor = self.anchor(phrase, region)
        if anchor is None:
            self.issues.append({'field': field, 'issue': 'anchor_missing', 'raw': phrase})
            # Fallbacks are limited to calibrated rows on an already verified
            # form; they are always recorded for review, never hidden successes.
            if fallback_y is not None:
                x0, _, x1, _ = region
                y = self.header_y + fallback_y * self.scale
                return (x0, y, x1, y + 6 * self.scale)
        return anchor

    def header(self):
        fields = {
            'subject_name': ('SUBJECTS NAME', 0, 0),
            'cdcr_number': ('SUBJECTS CDCR NUMBER', 0, 21.5),
            'county_case_number': ('COUNTY CASE NUMBER', 0, 43),
            'institution': ('NAME OF INSTITUTION', 0, 64.5),
            'completion_date': ('COMPLETION DATE OF CASE', 0.5, 0),
            'pc_subdivisions': ('APPLICABLE PC SECTION', 0.5, 43),
            'criminal_charge': ('CRIMINAL CHARGE', 0.5, 64.5),
        }
        result = {}
        for field, (phrase, half, offset) in fields.items():
            label = self.label(phrase, self.box(half - .015, offset - 5, half + .5, offset + 10),
                               field, fallback_y=offset)
            # Read between label rows, using the entire half-form width.
            # This also fixes long charge strings cut off by the old 200-point
            # crop. Keep all text lines in that cell rather than only line 1.
            lower = offset + (28 if offset == 64.5 else 21)
            area = (self.box(half - .015, 0, half + .5, 0)[0], label[3] + .3 * self.scale,
                    self.box(half, 0, half + .5, 0)[2], self.header_y + lower * self.scale)
            value = self.text(area).strip()
            if field in {'subject_name', 'cdcr_number', 'county_case_number', 'institution'}:
                # Remove only standalone trailing border/punctuation tokens.
                # Do not rewrite characters inside names or identifiers.
                cleaned = re.sub(r'(?:\s+[|_:;."_-]+)+$', '', value)
                if cleaned != value:
                    self.issues.append({'field': field, 'issue': 'header_border_noise_removed', 'raw': value})
                value = cleaned
            result[field] = value or None
        dates = self.text(self.box(.49, 28, 1.01, 43))
        result.update(extract_inclusive_dates(dates))
        result['total_claimed_amount'] = self.amount('TOTAL CLAIMED AMOUNT', 588, 'total_claimed_amount')
        revision = self.text(self.box(-.02, 595, 1.02, 630))
        match = re.search(r'REVISED\s+\d{2}/\d{2}', revision)
        result['form_revision'] = match.group(0) if match else None
        # Numeric strings can be plausible but wrong (e.g. 1306 -> 4306).
        # Use the form's own arithmetic as a REVIEW check, not an instruction
        # to replace the printed amount with a calculated or guessed number.
        components = [self.amount(phrase, offset, phrase, blank_zero=True)
                      for phrase, offset in [('TOTAL SALARIES BENEFITS', 409),
                                             ('TOTAL INDIRECT COSTS', 442),
                                             ('TOTAL DIRECT CHARGES', 572)]]
        total = read_number(result['total_claimed_amount'])
        numbers = [read_number(v, blank_zero=True) if v is not None else None for v in components]
        if total is not None and all(v is not None for v in numbers):
            if abs(total - sum(numbers)) > .05:
                self.issues.append({'field': 'total_claimed_amount', 'issue': 'total_arithmetic_mismatch',
                                    'raw': f'{total} vs components {numbers}'})
        return result

    def amount(self, phrase, offset, field, blank_zero=False):
        label = self.label(phrase, self.box(-.02, offset - 8, .48, offset + 10), field,
                           fallback_y=offset if field == 'total_claimed_amount' else None)
        if label is None:
            return None
        # Fix for double-width PDFs: the final numeric column is inside the
        # detected form, NOT at page.width. Add vertical tolerance for sloped
        # labels/amounts; the amount's glyphs need not share an exact baseline.
        text = self.text((self.left + .86 * (self.right - self.left),
                          label[1] - 3 * self.scale, self.right + 5 * self.scale,
                          label[3] + 4 * self.scale)).strip()
        # TOTAL RECOVERY: preserve every readable existing result. Only when
        # both anchor/fixed-position reading fail do we inspect actual borders.
        # This addresses shifted/tilted layouts without changing correct rows.
        if field == 'total_claimed_amount' and read_number(text) is None and self.page is not None:
            try:
                from total_cell_geometry import detect_cell
                raw, geometry = detect_cell(self.page, self)
                if read_number(raw) is None:
                    raise ValueError(f'Bottom-right cell has no single readable amount: {raw!r}')
                self.issues.append({'field': field, 'issue': 'total_cell_geometry_recovered',
                                    'raw': f'{raw}; {geometry}'})
                return raw
            except Exception as exc:
                # Never infer a total from another row or from component sums.
                # Retain the original failure and a reason for manual review.
                self.issues.append({'field': field, 'issue': 'total_cell_geometry_failed',
                                    'raw': str(exc)})
        return text

    def line_items(self, col_x=None):
        start = self.label('JOB CLASSIFICATIONS', self.box(-.02, 158, .30, 202),
                           'hours', fallback_y=181)
        # Crucial fix: row (11) must be in the LEFT summary area BELOW the
        # job rows. The TOTAL SALARIES column heading at the upper right is
        # outside this search region and cannot be chosen as the table end.
        end = self.label('TOTAL SALARIES', self.box(-.02, 370, .35, 403),
                         'hours', fallback_y=393)
        table_top, table_bottom = start[1], end[1]
        if table_bottom <= table_top + 40 * self.scale:
            raise ExtractionError('Invalid table bounds: end is not below start')
        body = self.region_words((self.left - 8 * self.scale, table_top + 20 * self.scale,
                                  self.right + 5 * self.scale, table_bottom - 2 * self.scale))
        # The old x thresholds still describe this revision's columns, but
        # now move/scale with the FORM. Explicit col_x overrides are interpreted
        # as the historical absolute thresholds for backward compatibility.
        cols = col_x or {k: self.left + (v - 54) * self.scale for k, v in DEFAULT_COL_X.items()}
        sorted_cols = sorted(cols.items(), key=lambda kv: kv[1])
        rows = []
        for line in word_lines(body, 3 * self.scale):
            cells = {k: [] for k in ['job_title'] + list(cols)}
            for w in line:
                key = 'job_title'
                for name, x in sorted_cols:
                    if w['x0'] >= x - 10 * self.scale:
                        key = name
                cells[key].append(w['text'])
            row = {k: ' '.join(v).strip() for k, v in cells.items()}
            if not row['job_title']:
                continue
            # Stable output roles prevent OCR spelling/punctuation variants
            # from creating hundreds of sparse Hours columns.
            raw_title = row['job_title']
            scores = sorted(((SequenceMatcher(None, normalized(raw_title), normalized(role)).ratio(), role)
                             for role in ROLES), reverse=True)
            if scores[0][0] < .78 or (len(scores)>1 and scores[0][0]-scores[1][0] < .06):
                self.issues.append({'field': 'hours', 'issue': 'unrecognized_job_title', 'raw': raw_title})
                continue
            row['job_title'] = scores[0][1]
            row['raw_job_title'] = raw_title
            # Zero is permissible only for a LOCATED role row with a blank
            # hours cell. A failed table or an unreadable number is never zero.
            row['hours_value'] = read_number(row['hours_worked'], self.issues,
                                            row['job_title'] + ' Hours', blank_zero=True)
            salary = read_number(row['total_sal_benefits'], blank_zero=True)
            if row['hours_value'] == 0 and salary is not None and salary > 0:
                # A blank hours cell next to positive compensation could be an
                # OCR omission. Do not turn that into a false observed zero.
                row['hours_value'] = None
                self.issues.append({'field': row['job_title'] + ' Hours',
                                    'issue': 'missing_hours_for_paid_role', 'raw': str(salary)})
            rows.append(row)
        if not rows or not any(r['hours_value'] is not None and r['hours_value'] > 0 for r in rows):
            raise ExtractionError('No readable positive hours in the located table; review OCR/layout')
        if len({r['job_title'] for r in rows}) != len(rows):
            raise ExtractionError('Duplicate role rows detected; refusing to overwrite hours')
        for role in ROLES[:6]:
            if role not in {r['job_title'] for r in rows}:
                self.issues.append({'field': role + ' Hours', 'issue': 'role_row_missing', 'raw': ''})
        return rows


def parse_form_1a_header(pdf_path, page_num=0, report_id=None, source_file=None, page_number=None, *, context=None):
    if context is None:
        with pdfplumber.open(pdf_path) as pdf:
            context = FormPage(pdf.pages[page_num])
    header = context.header()
    path = Path(pdf_path)
    header.update(report_id=report_id or f'{path.stem}_p{page_num + 1}',
                  source_file=source_file or path.name,
                  page_number=page_number if page_number is not None else page_num + 1)
    return header


def parse_form_1a_line_items(pdf_path, page_num=0, col_x=None, *, context=None):
    if context is None:
        with pdfplumber.open(pdf_path) as pdf:
            context = FormPage(pdf.pages[page_num])
    return context.line_items(col_x=col_x)


def build_wide_row(header, line_items, county, issues=None):
    row = {k: header[k] for k in ['report_id', 'source_file', 'page_number', 'county_case_number', 'subject_name', 'form_revision']}
    row.update(subject_cdcr_number=header['cdcr_number'], prison=header['institution'],
               criminal_charge_code=header['criminal_charge'], county=county)
    row['total_claimed_amount'] = read_number(header['total_claimed_amount'], issues, 'total_claimed_amount')
    # Export both printed dates as text; no month/year derivation or imputation.
    row['start_date'] = header.get('start_date')
    row['end_date'] = header.get('end_date')
    completion = header.get('completion_date') or ''
    row['case_status'] = 'In Process' if 'PROCESS' in completion.upper() else completion or None
    for item in line_items:
        row[item['job_title'] + ' Hours'] = item.get('hours_value', read_number(item['hours_worked'], blank_zero=True))
    return row


def extract_page(page, path, number, county):
    context = FormPage(page)
    header = parse_form_1a_header(path, number - 1, context=context)
    items = parse_form_1a_line_items(path, number - 1, context=context)
    row = build_wide_row(header, items, county, context.issues)
    for field in KEY_FIELDS:
        if row.get(field) is None:
            context.issues.append({'field': field, 'issue': 'missing_extracted_value', 'raw': ''})
    return row, context.issues


def process_pdf(pdf_path, county, verbose=False):
    rows, errors = [], []
    with pdfplumber.open(pdf_path) as pdf:
        for number, page in enumerate(pdf.pages, 1):
            try:
                row, review = extract_page(page, pdf_path, number, county)
                rows.append(row)
                errors.extend({'file': Path(pdf_path).name, 'page': number, **issue} for issue in review)
                if verbose:
                    print(f'page {number}: {row["subject_name"]}, {len(review)} review items')
            except Exception as exc:
                errors.append({'file': Path(pdf_path).name, 'page': number, 'error': str(exc)})
            finally:
                page.close()
    return rows, errors


def reextract_dataframe(df, pdf_folder, county=None, verbose=False):
    """Return (candidate, changes, review) for every supplied observation.

    Accepts the mislabels CSV's schema OR a full-year DataFrame. Requires a
    source_file and either page_number or a report_id ending in _pN. Duplicate
    indices/reports and row order are preserved. Page disagreements fail that
    row explicitly. Additional analysis columns are preserved, but changes to
    their source charge flag derived_fields_need_review.

    Successful new values replace extraction fields (including old nonmissing
    values); every difference is logged. Failed fields retain old values and
    receive a review item. A failed page retains its entire input row. This is
    a candidate dataset, not a claim that existing OCR digits are all correct.
    """
    if 'source_file' not in df or not ({'page_number', 'report_id'} & set(df.columns)):
        raise ValueError('Need source_file and page_number or report_id')
    records = df.to_dict('records')
    changes, review = [], []
    legacy_hours = [c for c in df.columns if c.endswith(' Hours') and c not in {r + ' Hours' for r in ROLES}]
    if legacy_hours:
        # Preserve caller columns, but make it explicit that only the seven
        # canonical roles were refreshed. Summing legacy aliases together with
        # the canonical columns would double-count some of the same hours.
        review.append({'field': 'hours', 'issue': 'legacy_hours_columns_retained',
                       'raw': ', '.join(legacy_hours)})
    groups = defaultdict(list)
    root = Path(pdf_folder).resolve()
    def missing(v):
        return v is None or (isinstance(v, str) and not v.strip()) or bool(pd.isna(v))
    def equal(a, b):
        if missing(a) or missing(b):
            return missing(a) and missing(b)
        return str(a) == str(b) or (isinstance(a, (int, float)) and isinstance(b, (int, float)) and a == b)
    for pos, record in enumerate(records):
        groups[str(record['source_file'])].append((pos, record))
    for source, entries in groups.items():
        if verbose:
            print(f'Re-extracting {len(entries)} reports from {source}', flush=True)
        path = (root / source).resolve()
        try:
            if path.parent != root:
                raise ValueError('source_file must name a PDF directly inside pdf_folder')
            with pdfplumber.open(path) as pdf:
                for pos, record in entries:
                    identity = {'input_row': pos, 'report_id': record.get('report_id'), 'source_file': source}
                    try:
                        match = re.search(r'_p(\d+)$', str(record.get('report_id', '')))
                        explicit = record.get('page_number')
                        if missing(explicit):
                            if not match:
                                raise ValueError('No valid page number')
                            number = int(match.group(1))
                        else:
                            value = float(explicit)
                            if not value.is_integer():
                                raise ValueError('page_number must be an integer')
                            number = int(value)
                            if match and int(match.group(1)) != number:
                                raise ValueError('page_number disagrees with report_id')
                        if not 1 <= number <= len(pdf.pages):
                            raise ValueError('page_number out of range')
                        identity['page_number'] = number
                        selected_county = county or record.get('county')
                        if missing(selected_county):
                            raise ValueError('Supply county argument or a county value in the input row')
                        page = pdf.pages[number - 1]
                        try:
                            fresh, notes = extract_page(page, path, number, selected_county)
                        finally:
                            page.close()
                        review.extend({**identity, **note} for note in notes)
                        for field, value in fresh.items():
                            # Preserve the caller's identifiers exactly; they
                            # are join keys, not values to silently regenerate.
                            if field in {'report_id', 'source_file'} and not missing(record.get(field)):
                                continue
                            old = record.get(field)
                            if missing(value):
                                if not missing(old):
                                    review.append({**identity, 'field': field, 'issue': 'retained_input_after_extraction_failure', 'raw': str(old)})
                                continue
                            if not equal(old, value):
                                changes.append({**identity, 'field': field, 'old_value': old, 'new_value': value})
                                record[field] = value
                                if field == 'criminal_charge_code':
                                    record['derived_fields_need_review'] = True
                        record.setdefault('derived_fields_need_review', False)
                    except Exception as exc:
                        review.append({**identity, 'field': 'page', 'issue': 'page_not_updated', 'raw': str(exc)})
        except Exception as exc:
            for pos, record in entries:
                review.append({'input_row': pos, 'report_id': record.get('report_id'), 'source_file': source,
                               'field': 'page', 'issue': 'file_not_updated', 'raw': str(exc)})
    result = pd.DataFrame(records, index=df.index) if records else df.copy()
    for field in ('start_date', 'end_date'):
        if field not in result:
            result[field] = None
    # Ensure unrepresented roles still have explicit missing values, not a
    # falsely inferred zero; retain any caller-provided extra hours columns.
    for role in ROLES:
        if role + ' Hours' not in result:
            result[role + ' Hours'] = float('nan')
    return (result, pd.DataFrame(changes, columns=['input_row','report_id','source_file','page_number','field','old_value','new_value']),
            pd.DataFrame(review, columns=['input_row','report_id','source_file','page_number','field','issue','raw']))


def process_county_folder(folder_path, county, out_dir='.', checkpoint_every=1):
    """
    Processes each PDF in turn. A file that can't even be opened (corrupt,
    offloaded-to-iCloud timeout, etc.) is logged as an error and skipped —
    it no longer aborts the whole run. Results are also written to disk
    after every `checkpoint_every` files, so an interrupted run still
    leaves a usable CSV of everything processed up to that point.
    """
    folder_path = Path(folder_path)
    pdf_files = sorted(folder_path.glob('*.pdf'))
    print(f'Found {len(pdf_files)} PDFs in {folder_path}')

    all_rows, all_errors = [], []
    for i, pdf_path in enumerate(pdf_files, start=1):
        print(f'Processing {pdf_path.name} ...')
        try:
            rows, errors = process_pdf(pdf_path, county=county)
            all_rows.extend(rows)
            all_errors.extend(errors)
            print(f'  -> {len(rows)} reports extracted, {len(errors)} pages skipped/errored')
        except Exception as e:
            # the file itself couldn't be opened/read at all — log it and move on
            all_errors.append({'file': pdf_path.name, 'page': None, 'error': f'{type(e).__name__}: {e}'})
            print(f'  -> FILE-LEVEL FAILURE, skipped: {type(e).__name__}: {e}')

        if i % checkpoint_every == 0:
            write_outputs(all_rows, all_errors, county=county, out_dir=out_dir)

    return all_rows, all_errors


def write_outputs(rows, errors, county, out_dir='.'):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    df = pd.DataFrame(rows)
    errors_df = pd.DataFrame(errors)

    reports_path = out_dir / f'{county}_reports_wide.csv'
    errors_path = out_dir / f'{county}_extraction_errors.csv'
    df.to_csv(reports_path, index=False)
    errors_df.to_csv(errors_path, index=False)

    print(f'\nWrote {len(df)} rows to {reports_path}')
    print(f'Wrote {len(errors_df)} rows to {errors_path}')
    return df, errors_df


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--pdf', help='One OCR PDF')
    mode.add_argument('--folder', help='Folder of OCR PDFs')
    mode.add_argument('--input-csv', help='Rows to re-extract (complete and incomplete rows are both allowed)')
    parser.add_argument('--pdf-folder', help='OCR PDF directory for --input-csv')
    parser.add_argument('--county', required=True)
    parser.add_argument('--out-dir', default='.')
    args = parser.parse_args()
    if args.input_csv:
        if not args.pdf_folder:
            parser.error('--input-csv requires --pdf-folder')
        output = Path(args.out_dir)
        output.mkdir(parents=True, exist_ok=True)
        destinations = [output / f'{args.county}_{suffix}.csv'
                        for suffix in ['reextracted', 'changes', 'review']]
        if Path(args.input_csv).resolve() in [p.resolve() for p in destinations]:
            parser.error('Output would overwrite input CSV; choose a different --out-dir')
        # Preserve textual IDs (including leading zeroes); numerical output
        # columns receive parsed numbers only when re-extraction succeeds.
        input_df = pd.read_csv(args.input_csv, dtype={'county_case_number': str, 'subject_cdcr_number': str})
        results = reextract_dataframe(input_df, args.pdf_folder, county=args.county, verbose=True)
        for frame, destination in zip(results, destinations):
            frame.to_csv(destination, index=False)
            print(f'Wrote {len(frame)} rows to {destination}')
    elif args.pdf:
        rows, errors = process_pdf(args.pdf, args.county, verbose=True)
        write_outputs(rows, errors, args.county, args.out_dir)
    else:
        rows, errors = process_county_folder(args.folder, args.county, args.out_dir)
        write_outputs(rows, errors, args.county, args.out_dir)
