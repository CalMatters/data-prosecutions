#!/usr/bin/env python3
"""OCR county PDFs with local staging and optional resumable page batches."""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def run_ocrmypdf(src, dst, oversample, jobs=None):
    cmd = ['ocrmypdf', '--oversample', str(oversample), '--force-ocr']
    if jobs is not None:
        cmd.extend(['--jobs', str(jobs)])
    cmd.extend([str(src), str(dst)])
    return subprocess.run(cmd, capture_output=True, text=True)


def run_chunked_ocr(src, dst, checkpoint_dir, oversample, jobs, chunk_pages):
    """Checkpoint page batches; publish the merged PDF only after all succeed."""
    import pikepdf

    checkpoint_dir = Path(checkpoint_dir)
    checkpoint_dir.mkdir(parents=True, exist_ok=True)
    with open(src, 'rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    manifest = {'source_sha256': digest, 'oversample': oversample,
                'chunk_pages': chunk_pages}
    manifest_path = checkpoint_dir / 'manifest.json'
    if manifest_path.exists():
        if json.loads(manifest_path.read_text()) != manifest:
            raise ValueError(f'Checkpoint settings/source differ: {checkpoint_dir}; '
                             'use a different output suffix to preserve existing work')
    else:
        manifest_path.write_text(json.dumps(manifest, indent=2) + '\n')

    parts = []
    with pikepdf.open(src) as original:
        page_count = len(original.pages)
        for first in range(0, page_count, chunk_pages):
            last = min(first + chunk_pages, page_count)
            part = checkpoint_dir / f'pages_{first + 1:05d}_{last:05d}.pdf'
            parts.append(part)
            if part.exists():
                with pikepdf.open(part) as saved:
                    if len(saved.pages) != last - first:
                        raise ValueError(f'Invalid checkpoint page count: {part}')
                print(f'    reuse pages {first + 1}-{last}/{page_count}', flush=True)
                continue
            print(f'    OCR pages {first + 1}-{last}/{page_count}', flush=True)
            with tempfile.TemporaryDirectory(prefix='ocr_batch_') as batch:
                batch = Path(batch)
                batch_src, batch_dst = batch / 'input.pdf', batch / 'output.pdf'
                with pikepdf.new() as subset:
                    subset.pages.extend(original.pages[first:last])
                    subset.save(batch_src)
                result = run_ocrmypdf(batch_src, batch_dst, oversample, jobs)
                part.with_suffix('.log').write_text(result.stdout + result.stderr)
                if result.returncode:
                    return result
                with pikepdf.open(batch_dst) as completed:
                    if len(completed.pages) != last - first:
                        raise ValueError(f'OCR changed page count for pages {first + 1}-{last}')
                partial = part.with_suffix('.partial.pdf')
                shutil.copy2(batch_dst, partial)
                partial.replace(part)
            print(f'    checkpointed {last}/{page_count} pages', flush=True)

        # Keep QPDF's repeated stream reads off potentially cloud-backed paths.
        with tempfile.TemporaryDirectory(prefix='ocr_merge_', dir='/private/tmp') as local:
            with pikepdf.new() as merged:
                for part in parts:
                    print(f'    staging merge batch {part.name}', flush=True)
                    staged = Path(local) / part.name
                    shutil.copy2(part, staged)
                    with pikepdf.open(staged) as completed:
                        merged.pages.extend(completed.pages)
                for key, value in original.docinfo.items():
                    merged.docinfo[key] = str(value)
                print(f'    saving merged PDF ({page_count} pages)', flush=True)
                merged.save(dst)
    return subprocess.CompletedProcess(['ocrmypdf', 'chunked'], 0, '', '')


def ocr_county_folder(src_folder, dst_folder, suffix='_scanned_v2', oversample=300,
                     file_filter=None, stage_temp=True, jobs=None, chunk_pages=None):
    src_folder, dst_folder = Path(src_folder), Path(dst_folder)
    dst_folder.mkdir(parents=True, exist_ok=True)
    log_path = dst_folder / '_ocr_log.txt'
    pdfs = sorted(src_folder.glob('*.pdf'))
    if file_filter:
        pdfs = [pdf for pdf in pdfs if file_filter in pdf.name]
    print(f'Found {len(pdfs)} PDFs in {src_folder}')
    failures = 0
    with open(log_path, 'a') as log:
        for src in pdfs:
            dst = dst_folder / f'{src.stem}{suffix}.pdf'
            if dst.exists():
                print(f'  skip (already done): {src.name}')
                continue
            print(f'  processing: {src.name} ...', flush=True)
            try:
                if stage_temp:
                    with tempfile.TemporaryDirectory(prefix='ocr_county_', dir='/private/tmp') as tmp:
                        tmp_dir = Path(tmp)
                        tmp_src, tmp_dst = tmp_dir / src.name, tmp_dir / dst.name
                        print('    staging source in /private/tmp ...', flush=True)
                        shutil.copy2(src, tmp_src)
                        if chunk_pages:
                            result = run_chunked_ocr(
                                tmp_src, tmp_dst, dst_folder / (dst.stem + '_parts'),
                                oversample, jobs, chunk_pages)
                        else:
                            result = run_ocrmypdf(tmp_src, tmp_dst, oversample, jobs=jobs)
                        if result.returncode == 0:
                            shutil.move(tmp_dst, dst)
                else:
                    if chunk_pages:
                        raise ValueError('--chunk-pages requires temporary staging')
                    result = run_ocrmypdf(src, dst, oversample, jobs=jobs)
                status = 'OK' if result.returncode == 0 else f'FAILED ({result.returncode})'
                stderr_tail = result.stderr[-500:]
            except Exception as exc:
                status, stderr_tail = f'FAILED ({type(exc).__name__})', str(exc)
            log.write(f'{src.name} -> {dst.name}: {status}\n')
            if status != 'OK':
                failures += 1
                log.write(stderr_tail + '\n')
            log.flush()
            print(f'  {src.name}: {status}')
    print(f'Done. See {log_path} for the full log.')
    return failures


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--src', required=True, help='Source folder containing raw PDFs')
    parser.add_argument('--dst', required=True, help='Destination folder for OCR PDFs')
    parser.add_argument('--suffix', default='_scanned_v2', help='Suffix for output filenames')
    parser.add_argument('--oversample', type=int, default=300, help='Oversample DPI for OCR')
    parser.add_argument('--file', help='Only process PDFs whose filename contains this text')
    parser.add_argument('--no-stage-temp', action='store_true',
                        help='Run OCR directly on source/destination paths')
    parser.add_argument('--jobs', type=int, help='Pass a fixed --jobs value to ocrmypdf')
    parser.add_argument('--chunk-pages', type=int,
                        help='OCR resumable page batches, then merge (e.g. 100)')
    args = parser.parse_args()
    if args.chunk_pages is not None and args.chunk_pages < 1:
        parser.error('--chunk-pages must be positive')
    if args.chunk_pages and args.no_stage_temp:
        parser.error('--chunk-pages requires temporary staging')
    failures = ocr_county_folder(
        args.src, args.dst, suffix=args.suffix, oversample=args.oversample,
        file_filter=args.file, stage_temp=not args.no_stage_temp,
        jobs=args.jobs, chunk_pages=args.chunk_pages)
    sys.exit(1 if failures else 0)
