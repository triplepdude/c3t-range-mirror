#!/usr/bin/env python3
"""Turn a published deck into the frames a browser needs to behave like PowerPoint.

A PDF of a deck is the deck with the teaching taken out: every build collapsed to its final
state, so the room sees the answer at the same moment as the question, and every video
reduced to a still of somebody's thumbnail. These decks are mostly build and video now, so
that is most of the lesson.

The trick here is that the deck already says exactly what happens on each click. `p:timing`
carries the main sequence, in order, naming the shape - or the single paragraph - that
appears at each one. So a build state is not something to guess at or re-implement: state k
is the deck with everything revealed after click k removed. Render one copy of the deck per
state and page i of state k is exactly what the room sees after k clicks on slide i.

That keeps one source of truth. The viewer is derived from the .pptx the same way the PDF
is, so a change to the slide code cannot leave the browser showing something else.

Videos are the other half. A clip is a picture shape whose relationship points at a YouTube
embed, so its rectangle and its URL both come out of the file, and the viewer floats a real
iframe over that rectangle. The clip plays in the browser, from the same start to the same
end, because it is the same URL PowerPoint uses.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from pptx import Presentation

P = 'http://schemas.openxmlformats.org/presentationml/2006/main'
A = 'http://schemas.openxmlformats.org/drawingml/2006/main'
R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
NS = {'p': P, 'a': A, 'r': R}
EMU_PER_INCH = 914400
RENDER_IMAGE = os.environ.get('C3T_RENDER_IMAGE', 'c3t-render:local')


def click_groups(slide):
    """What appears on each click of this slide, in order.

    Returns a list, one entry per click, of (shape ids revealed whole, {shape id: [paragraph
    indices]}). Everything not named here is on screen before the first click.
    """
    groups = []
    for seq in slide._element.iterfind(f'.//{{{P}}}seq'):
        for group in seq.findall('./p:cTn/p:childTnLst/p:par', NS):
            whole, paragraphs = set(), {}
            for target in group.findall('.//p:spTgt', NS):
                shape_id = int(target.get('spid'))
                span = target.find('.//p:pRg', NS)
                if span is None:
                    whole.add(shape_id)
                else:
                    paragraphs.setdefault(shape_id, []).append(int(span.get('st')))
            groups.append((whole, paragraphs))
    return groups


def video_on(slide):
    """The clip this slide plays, as a fraction of the slide, or None.

    Fractions rather than points: the viewer scales the slide to whatever width the browser
    gives it, and a rectangle in inches would only be right at one zoom level.
    """
    for pic in slide._element.iterfind(f'.//{{{P}}}pic'):
        link = pic.find('.//a:videoFile', NS)
        if link is None:
            continue
        rel_id = link.get(f'{{{R}}}link')
        relationship = slide.part.rels.get(rel_id)
        if relationship is None or not relationship.is_external:
            continue
        off = pic.find('.//a:off', NS)
        ext = pic.find('.//a:ext', NS)
        if off is None or ext is None:
            continue
        return {'url': relationship.target_ref,
                'x': int(off.get('x')), 'y': int(off.get('y')),
                'cx': int(ext.get('cx')), 'cy': int(ext.get('cy'))}
    return None


def hold_back(slide, from_click):
    """Remove everything this slide reveals on `from_click` and after."""
    groups = click_groups(slide)
    by_shape = {}
    drop_whole = set()
    for whole, paragraphs in groups[from_click:]:
        drop_whole |= whole
        for shape_id, indices in paragraphs.items():
            by_shape.setdefault(shape_id, []).extend(indices)
    for shape in list(slide.shapes):
        if shape.shape_id in drop_whole:
            shape._element.getparent().remove(shape._element)
            continue
        indices = by_shape.get(shape.shape_id)
        if not indices or not shape.has_text_frame:
            continue
        body = shape.text_frame._txBody
        paras = body.findall('./a:p', NS)
        # Descending, so removing one does not shift the index of the next.
        for index in sorted(set(indices), reverse=True):
            if 0 <= index < len(paras):
                body.remove(paras[index])
    # The timing tree now names shapes that are gone, and nothing renders it anyway.
    for timing in slide._element.findall('./p:timing', NS):
        slide._element.remove(timing)


def plan(deck):
    """How many frames each slide needs, and what it plays."""
    prs = Presentation(str(deck))
    slides = []
    for number, slide in enumerate(prs.slides, 1):
        slides.append({'slide': number,
                       'clicks': len(click_groups(slide)),
                       'video': video_on(slide)})
    width = prs.slide_width or int(13.333 * EMU_PER_INCH)
    height = prs.slide_height or int(7.5 * EMU_PER_INCH)
    return slides, width, height


def write_states(deck, scratch, most_clicks):
    """One copy of the deck per build state, state k holding back click k onwards."""
    states = []
    for k in range(most_clicks + 1):
        prs = Presentation(str(deck))
        for slide in prs.slides:
            hold_back(slide, k)
        path = scratch / f'state-{k:02d}.pptx'
        prs.save(str(path))
        states.append(path)
    return states


def render(paths, outdir):
    """LibreOffice, once, for every state. No network, and nothing of this host mounted."""
    outdir.mkdir(parents=True, exist_ok=True)
    os.chmod(outdir, 0o777)
    result = subprocess.run(
        ['docker', 'run', '--rm', '--network', 'none', '--memory', '3g', '--cpus', '4',
         '-v', f'{paths[0].parent}:/in:ro', '-v', f'{outdir}:/out', RENDER_IMAGE]
        + [f'/in/{p.name}' for p in paths],
        capture_output=True, text=True)
    missing = [p.stem for p in paths if not (outdir / f'{p.stem}.pdf').is_file()]
    if missing:
        detail = (result.stderr or result.stdout or '').strip().splitlines()
        raise RuntimeError(f'states did not render: {missing}; '
                           + (detail[-1] if detail else 'no output'))
    return [outdir / f'{p.stem}.pdf' for p in paths]


def slice_pages(pdfs, frames_dir, slides, width_px):
    """One JPEG per frame: slide i at state k is page i of the state-k render."""
    frames_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(frames_dir, 0o777)
    subprocess.run(
        ['docker', 'run', '--rm', '--network', 'none',
         '-v', f'{pdfs[0].parent}:/pdf:ro', '-v', f'{frames_dir}:/out',
         '--entrypoint', 'bash', RENDER_IMAGE, '-c',
         'for f in /pdf/state-*.pdf; do n=$(basename "$f" .pdf); '
         f'pdftoppm -jpeg -r {max(60, width_px // 14)} -scale-to-x {width_px} -scale-to-y -1 '
         '"$f" "/out/$n"; done'],
        capture_output=True, text=True, check=True)
    manifest = []
    for entry in slides:
        number, wanted = entry['slide'], entry['clicks'] + 1
        names = []
        for k in range(wanted):
            produced = frames_dir / f'state-{k:02d}-{number:02d}.jpg'
            if not produced.is_file():                      # poppler pads to the page count
                produced = frames_dir / f'state-{k:02d}-{number:03d}.jpg'
            if not produced.is_file():
                break
            final = frames_dir / f'{number:03d}-{k:02d}.jpg'
            produced.replace(final)
            os.chmod(final, 0o644)
            names.append(final.name)
        manifest.append({**entry, 'frames': names})
    for leftover in frames_dir.glob('state-*'):
        leftover.unlink()
    return manifest


def build(deck, outdir, width_px=1280):
    """Everything: states, render, slice, manifest."""
    slides, width, height = plan(deck)
    most = max((s['clicks'] for s in slides), default=0)
    scratch = Path(tempfile.mkdtemp(prefix='c3t-frames-', dir='/tmp'))
    try:
        os.chmod(scratch, 0o755)
        states = write_states(deck, scratch, most)
        pdfs = render(states, scratch / 'pdf')
        manifest = slice_pages(pdfs, outdir, slides, width_px)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    for entry in manifest:
        video = entry.get('video')
        if video:
            entry['video'] = {'url': video['url'],
                              'left': round(100 * video['x'] / width, 4),
                              'top': round(100 * video['y'] / height, 4),
                              'width': round(100 * video['cx'] / width, 4),
                              'height': round(100 * video['cy'] / height, 4)}
    return {'deck': deck.name, 'aspect': round(width / height, 6), 'slides': manifest}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('deck', type=Path)
    ap.add_argument('--out', type=Path, required=True, help='directory for the frames')
    ap.add_argument('--width', type=int, default=1280)
    args = ap.parse_args(argv)
    result = build(args.deck, args.out, args.width)
    (args.out / 'frames.json').write_text(json.dumps(result, indent=1))
    os.chmod(args.out / 'frames.json', 0o644)
    total = sum(len(s['frames']) for s in result['slides'])
    print(f"{result['deck']}: {len(result['slides'])} slides, {total} frames, "
          f"{sum(1 for s in result['slides'] if s.get('video'))} with video")
    return 0


if __name__ == '__main__':
    sys.exit(main())
