"""The role manuals as web pages, from the one place they are written.

The manuals are prose in docs/manuals.py. They reach a terminal through `c3t howto` and paper
through `make manuals`, and until this they reached a browser only as four pages somebody
published by hand in September and nobody has regenerated since. The cadet handbook's first
section is how to get on the range the first time, and the only places to read it were a
terminal on the range and a file the cadet did not have.

This renders the same text, with the same small vocabulary the Word generator reads:
`# ## ###` headings, `- ` bullets, `1. ` numbers, `| a | b |` tables, ``` blocks, `> `
callouts, `**bold**` and `inline code`. Everything else is text, and all of it is escaped.
"""
from html import escape
import re

HEADING = re.compile(r'^#{1,3} ')
NUMBERED = re.compile(r'^\d+\. ')
ROLE_MANUAL = (('cic', 'cic'), ('xo', 'xo'), ('platform_owner', 'xo'),
               ('section_leader', 'sl'), ('coach', 'sl'))
SHORT = {'cadet': 'Cadet', 'sl': 'Section Leader', 'xo': 'XO', 'cic': 'CIC'}


def manual_for(roles):
    """Which manual this account's roles earn them. Falls through to the cadet handbook."""
    for role, manual in ROLE_MANUAL:
        if role in (roles or []):
            return manual
    return 'cadet'


def load():
    """docs/manuals.py: a sibling in the image, a top-level module from the source tree."""
    try:
        from . import manuals
    except ImportError:
        import manuals
    return manuals.MANUALS


def inline(text):
    """`code` and **bold**, escaped. Nothing else is markup."""
    out = []
    for piece in re.split(r'(`[^`]+`|\*\*[^*]+\*\*)', text):
        if piece.startswith('`') and piece.endswith('`') and len(piece) > 1:
            out.append('<code>' + escape(piece[1:-1]) + '</code>')
        elif piece.startswith('**') and piece.endswith('**') and len(piece) > 3:
            out.append('<strong>' + escape(piece[2:-2]) + '</strong>')
        else:
            out.append(escape(piece))
    return ''.join(out)


def cells(row):
    """Split a table row on its bars, but not on a bar inside `code`."""
    parts, current, in_code = [], '', False
    for char in row.strip().strip('|'):
        if char == '`':
            in_code = not in_code
        if char == '|' and not in_code:
            parts.append(current.strip())
            current = ''
        else:
            current += char
    parts.append(current.strip())
    return parts


def is_row(stripped):
    """A table row is fenced by bars at both ends. `| head -5` at the start of a wrapped line is not one."""
    return len(stripped) > 1 and stripped.startswith('|') and stripped.endswith('|')


def is_note(stripped):
    return stripped == '>' or stripped.startswith('> ')


def is_item(stripped):
    return stripped.startswith('- ') or bool(NUMBERED.match(stripped))


def interrupts(stripped):
    """Whether a line ends the paragraph or the list item above it without a blank line between.

    A fence, a heading, a table row and a callout do. A list marker does not: prose is wrapped
    where the column runs out, and a wrapped line is free to begin with "200. " or "- ", or
    with an option like -Y. A list begins after a blank line, as everything written here
    already did.
    """
    return bool(stripped.startswith('```') or HEADING.match(stripped) or is_row(stripped)
                or is_note(stripped))


def blocks(body):
    """The manual as (kind, payload): h1 h2 h3 p note (text), ul ol (items), table (rows), pre (lines).

    Every pass through the loop consumes at least one line. It did not always: a line that
    began with a block's first character without being that block - "-Y http" wrapped to the
    start of a line, "#hashtag", ">9000" - matched no branch, was refused by the paragraph
    branch as well, and came out as an empty paragraph for ever. A guide with one such line
    hung the page that rendered it.
    """
    lines = body.strip('\n').split('\n')
    at = 0
    while at < len(lines):
        stripped = lines[at].strip()
        if not stripped:
            at += 1
        elif stripped.startswith('```'):
            code = []
            at += 1
            while at < len(lines) and not lines[at].strip().startswith('```'):
                code.append(lines[at])
                at += 1
            at += 1
            yield 'pre', code
        elif HEADING.match(stripped):
            marks, _, text = stripped.partition(' ')
            at += 1
            yield f'h{len(marks)}', text.strip()
        elif is_row(stripped):
            rows = []
            while at < len(lines) and is_row(lines[at].strip()):
                row = cells(lines[at])
                if not all(re.fullmatch(r':?-{3,}:?', cell) for cell in row):
                    rows.append(row)
                at += 1
            yield 'table', rows
        elif is_note(stripped):
            said = []
            while at < len(lines) and is_note(lines[at].strip()):
                said.append(lines[at].strip().lstrip('>').strip())
                at += 1
            yield 'note', ' '.join(part for part in said if part)
        elif is_item(stripped):
            ordered = not stripped.startswith('- ')
            items = []
            while at < len(lines):
                here = lines[at].strip()
                if not here or interrupts(here):
                    break
                if is_item(here):
                    if here.startswith('- ') == ordered:    # the other kind of list starts here
                        break
                    items.append(NUMBERED.sub('', here) if ordered else here[2:])
                else:
                    items[-1] += ' ' + here                # a wrapped line of the item above
                at += 1
            yield ('ol' if ordered else 'ul'), items
        else:
            said = [stripped]
            at += 1
            while at < len(lines):
                here = lines[at].strip()
                if not here or interrupts(here):
                    break
                said.append(here)
                at += 1
            yield 'p', ' '.join(said)


def anchor(text, taken):
    base = re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-') or 'section'
    name, count = base, 2
    while name in taken:
        name, count = f'{base}-{count}', count + 1
    taken.add(name)
    return name


def to_html(body):
    """(article html, [(anchor, heading)] for the contents list)."""
    out, contents, taken = [], [], set()
    for kind, payload in blocks(body):
        if kind in ('h1', 'h2', 'h3'):
            name = anchor(payload, taken)
            if kind == 'h2':
                contents.append((name, payload))
            out.append(f'<{kind} id="{name}">{inline(payload)}</{kind}>')
        elif kind == 'p':
            out.append('<p>' + inline(payload) + '</p>')
        elif kind == 'note':
            out.append('<p class="note">' + inline(payload) + '</p>')
        elif kind in ('ul', 'ol'):
            out.append(f'<{kind}>' + ''.join('<li>' + inline(item) + '</li>' for item in payload) + f'</{kind}>')
        elif kind == 'pre':
            out.append('<pre>' + escape('\n'.join(payload)) + '</pre>')
        elif kind == 'table' and payload:
            head, rest = payload[0], payload[1:]
            out.append('<div class="wide"><table><thead><tr>' + ''.join('<th>' + inline(c) + '</th>' for c in head)
                       + '</tr></thead><tbody>'
                       + ''.join('<tr>' + ''.join('<td>' + inline(c) + '</td>' for c in row) + '</tr>' for row in rest)
                       + '</tbody></table></div>')
    return '\n'.join(out), contents
