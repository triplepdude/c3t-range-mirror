#!/usr/bin/env python3
"""Render the four role manuals to Word documents.

WHY THIS EXISTS RATHER THAN FOUR .docx FILES IN THE REPOSITORY. A manual that is a binary
blob drifts: the platform changes, the manual does not, and nobody can see the difference in
a diff. The text lives in manuals.py as plain prose, this renders it, and `make manuals`
rebuilds all four. A pull request that changes what a Section Leader has to do shows up as a
change to the sentence that says so.

The markup is deliberately thin - headings, bullets, numbers, tables, code, callouts - so
somebody editing their own section's manual at 1745 is editing prose, not a document format.

    python3 docs/manualgen.py --out out/manuals
"""
import argparse
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

INK = '1A1A1A'
MUTED = '6B6B6B'
RULE = 'C9C9C9'


def _docx():
    try:
        import docx                                                    # noqa: F401
    except ImportError:
        raise SystemExit(
            'python-docx is not importable.\n'
            '  pip install --target /tmp/c3t-libs python-docx\n'
            '  PYTHONPATH=/tmp/c3t-libs python3 docs/manualgen.py')
    return __import__('docx')


def _shade(cell, colour):
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement
    element = OxmlElement('w:shd')
    element.set(qn('w:val'), 'clear')
    element.set(qn('w:fill'), colour)
    cell._tc.get_or_add_tcPr().append(element)


def _rule_above(paragraph, colour):
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement
    borders = OxmlElement('w:pBdr')
    top = OxmlElement('w:top')
    top.set(qn('w:val'), 'single')
    top.set(qn('w:sz'), '8')
    top.set(qn('w:space'), '6')
    top.set(qn('w:color'), colour)
    borders.append(top)
    paragraph._p.get_or_add_pPr().append(borders)


def _runs(paragraph, text, mono_name='Consolas'):
    """Inline `code` and **bold**, and nothing else. Anything more is a document format."""
    from docx.shared import RGBColor
    for piece in re.split(r'(`[^`]+`|\*\*[^*]+\*\*)', text):
        if not piece:
            continue
        if piece.startswith('`') and piece.endswith('`') and len(piece) > 1:
            run = paragraph.add_run(piece[1:-1])
            run.font.name = mono_name
            run.font.color.rgb = RGBColor(0x00, 0x3A, 0x5C)
        elif piece.startswith('**') and piece.endswith('**') and len(piece) > 3:
            paragraph.add_run(piece[2:-2]).bold = True
        else:
            paragraph.add_run(piece)


STARTS = ('#', '-', '|', '>', '```')


def _unwrap(lines):
    """Join a block that was wrapped in the source back into one paragraph.

    The prose in manuals.py is hard-wrapped so it reads in an editor and diffs a sentence at
    a time. Word does its own wrapping, so a source line break inside a paragraph must not
    become a paragraph break - which is exactly what it did, and it split a bullet in two.
    """
    joined, current = [], None
    for line in lines:
        stripped = line.strip()
        starts_block = (not stripped or stripped.startswith(STARTS)
                        or re.match(r'^\d+\. ', stripped))
        if current is not None and not starts_block:
            current += ' ' + stripped
            continue
        # A callout is written as consecutive "> " lines, so those continue rather than
        # each becoming its own one-line callout with its own rule above it.
        if current is not None and current.startswith('>') and stripped.startswith('> '):
            current += ' ' + stripped[2:]
            continue
        if current is not None:
            joined.append(current)
            current = None
        if stripped.startswith('```'):
            joined.append(line)
            continue
        if stripped and (stripped.startswith(('-', '>')) or re.match(r'^\d+\. ', stripped)
                         or not stripped.startswith(('#', '|'))):
            current = stripped
        else:
            joined.append(line)
    if current is not None:
        joined.append(current)
    return joined


def render(manual, path):
    docx = _docx()
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, Inches, RGBColor

    document = docx.Document()
    accent = manual['accent']

    normal = document.styles['Normal']
    normal.font.name = 'Calibri'
    normal.font.size = Pt(10.5)
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.line_spacing = 1.15
    for section in document.sections:
        section.left_margin = section.right_margin = Inches(0.9)
        section.top_margin = section.bottom_margin = Inches(0.8)

    eyebrow = document.add_paragraph()
    run = eyebrow.add_run(manual['eyebrow'].upper())
    run.font.size = Pt(8)
    run.font.bold = True
    run.font.color.rgb = RGBColor.from_string(accent)
    eyebrow.paragraph_format.space_after = Pt(2)

    heading = document.add_paragraph()
    run = heading.add_run(manual['title'])
    run.font.size = Pt(26)
    run.font.bold = True
    run.font.color.rgb = RGBColor.from_string(INK)
    heading.paragraph_format.space_after = Pt(2)

    subtitle = document.add_paragraph()
    run = subtitle.add_run(manual['subtitle'])
    run.font.size = Pt(11)
    run.font.color.rgb = RGBColor.from_string(MUTED)
    subtitle.paragraph_format.space_after = Pt(14)

    lines = _unwrap(manual['body'].strip('\n').split('\n'))
    index, pending_table = 0, []
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()

        if stripped.startswith('|'):
            pending_table.append(stripped)
            index += 1
            if index < len(lines) and lines[index].strip().startswith('|'):
                continue
            rows = [[cell.strip() for cell in row.strip('|').split('|')]
                    for row in pending_table if not set(row.replace('|', '').strip()) <= set('-: ')]
            pending_table = []
            if rows:
                table = document.add_table(rows=len(rows), cols=len(rows[0]))
                table.style = 'Table Grid'
                for r, row in enumerate(rows):
                    for c, text in enumerate(row[:len(rows[0])]):
                        cell = table.cell(r, c)
                        cell.text = ''
                        paragraph = cell.paragraphs[0]
                        paragraph.paragraph_format.space_after = Pt(2)
                        _runs(paragraph, text)
                        if r == 0:
                            for run in paragraph.runs:
                                run.bold = True
                            _shade(cell, 'F2F2F2')
                document.add_paragraph().paragraph_format.space_after = Pt(4)
            continue

        if stripped.startswith('```'):
            block = []
            index += 1
            while index < len(lines) and not lines[index].strip().startswith('```'):
                block.append(lines[index])
                index += 1
            index += 1
            paragraph = document.add_paragraph()
            paragraph.paragraph_format.left_indent = Inches(0.22)
            paragraph.paragraph_format.space_before = Pt(4)
            paragraph.paragraph_format.space_after = Pt(8)
            run = paragraph.add_run('\n'.join(block))
            run.font.name = 'Consolas'
            run.font.size = Pt(9.5)
            run.font.color.rgb = RGBColor.from_string('00385A')
            continue

        index += 1
        if not stripped:
            continue

        if stripped.startswith('### '):
            paragraph = document.add_paragraph()
            run = paragraph.add_run(stripped[4:])
            run.font.size = Pt(11)
            run.font.bold = True
            run.font.color.rgb = RGBColor.from_string(INK)
            paragraph.paragraph_format.space_before = Pt(10)
            paragraph.paragraph_format.space_after = Pt(3)
        elif stripped.startswith('## '):
            paragraph = document.add_paragraph()
            run = paragraph.add_run(stripped[3:])
            run.font.size = Pt(15)
            run.font.bold = True
            run.font.color.rgb = RGBColor.from_string(accent)
            paragraph.paragraph_format.space_before = Pt(16)
            paragraph.paragraph_format.space_after = Pt(5)
            _rule_above(paragraph, RULE)
        elif stripped.startswith('> '):
            paragraph = document.add_paragraph()
            paragraph.paragraph_format.left_indent = Inches(0.22)
            paragraph.paragraph_format.space_before = Pt(6)
            _rule_above(paragraph, accent)
            _runs(paragraph, stripped[2:])
            for run in paragraph.runs:
                run.font.size = Pt(10)
                if not run.bold:
                    run.font.color.rgb = RGBColor.from_string('3C3C3C')
        elif re.match(r'^\d+\. ', stripped):
            paragraph = document.add_paragraph(style='List Number')
            _runs(paragraph, re.sub(r'^\d+\. ', '', stripped))
        elif stripped.startswith('- '):
            paragraph = document.add_paragraph(style='List Bullet')
            _runs(paragraph, stripped[2:])
        else:
            paragraph = document.add_paragraph()
            _runs(paragraph, stripped)

    footer = document.sections[0].footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = footer.add_run(manual['footer'])
    run.font.size = Pt(8)
    run.font.color.rgb = RGBColor.from_string(MUTED)

    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(path))
    return path


def main(argv=None):
    import manuals
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=Path('out/manuals'))
    parser.add_argument('--only', help='one manual key: cadet, sl, xo, cic')
    args = parser.parse_args(argv)
    wanted = manuals.MANUALS if not args.only else {args.only: manuals.MANUALS[args.only]}
    for key, manual in wanted.items():
        written = render(manual, args.out / manual['filename'])
        print(f'{key:6s} -> {written}  ({written.stat().st_size // 1024} KB)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
