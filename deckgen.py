"""Drawing engine for C3T practice decks, built on the West Point / C3T theme."""
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR, MSO_AUTO_SIZE
from pptx.enum.shapes import MSO_SHAPE
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml import parse_xml
from pptx.oxml.ns import nsdecls, qn
from xml.sax.saxutils import quoteattr
import copy
import io
import itertools
import os
import urllib.request

# ---------------------------------------------------------------- palette
NAVY   = RGBColor(0x0B, 0x25, 0x45)
INK    = RGBColor(0x1A, 0x1A, 0x1A)
GOLD   = RGBColor(0xBF, 0x9A, 0x6A)   # theme rule colour
DKGOLD = RGBColor(0x8A, 0x6A, 0x3C)
WHITE  = RGBColor(0xFF, 0xFF, 0xFF)
PAPER  = RGBColor(0xF4, 0xF2, 0xEE)
MUTED  = RGBColor(0x5F, 0x5F, 0x5F)
LINE   = RGBColor(0xD8, 0xD3, 0xCA)
CODEBG = RGBColor(0x1C, 0x20, 0x26)
CODEFG = RGBColor(0xE6, 0xE6, 0xE6)
CODEAC = RGBColor(0xC9, 0xB4, 0x7E)

SECTION_COLORS = {
    "black": RGBColor(0x1A, 0x1A, 0x1A),
    "gold":  RGBColor(0xB8, 0x86, 0x0B),
    "grey":  RGBColor(0x5A, 0x65, 0x70),
    "red":   RGBColor(0x9B, 0x1B, 0x1B),
}

BODY = "Arial"
HEAD = "Arial"
MONO = "Courier New"

SW, SH = 13.333, 7.5
ML, MR = 0.55, 0.55
CW = SW - ML - MR          # 12.233 content width
TOP = 1.46                 # below the black header bar
BOT = 6.92                 # above the footer strip


# ---------------------------------------------------------------- helpers
def _hang(p, marL=0.20):
    """Hanging indent so wrapped lines align under the text, not the marker."""
    pPr = p._p.get_or_add_pPr()
    pPr.set("marL", str(int(marL * 914400)))
    pPr.set("indent", str(-int(marL * 914400)))


def _tf(shape):
    tf = shape.text_frame
    tf.word_wrap = True
    tf.auto_size = MSO_AUTO_SIZE.NONE
    tf.margin_left = tf.margin_right = Inches(0.10)
    tf.margin_top = tf.margin_bottom = Inches(0.06)
    return tf


def _para(tf, text, size, color, bold=False, italic=False, font=BODY,
          space_before=0, space_after=4, align=PP_ALIGN.LEFT, first=False,
          line_spacing=None):
    p = tf.paragraphs[0] if first else tf.add_paragraph()
    p.alignment = align
    p.space_before = Pt(space_before)
    p.space_after = Pt(space_after)
    if line_spacing:
        p.line_spacing = line_spacing
    r = p.add_run()
    r.text = text
    f = r.font
    f.size = Pt(size)
    f.bold = bold
    f.italic = italic
    f.name = font
    f.color.rgb = color
    return p


CODE_STEPS = (11.5, 10.5, 9.5)   # sizes codeblock falls back to, largest first


def code_cols(w, size):
    """Characters per rendered line in a codeblock of width w.

    Courier New advances 0.6 em. The frame loses codeblock's 0.16 + 0.10 side margins plus
    the roundRect preset text inset (about 0.05 a side at adj=0.06), and rounding down keeps
    the estimate on the safe side.
    """
    return max(8, int((w - 0.26 - 0.10) / (0.6 * size / 72.0)))


def _wrapped(lines, cols):
    """Rendered line count. card() word-wraps and never clips, so the card has to be sized
    from this rather than from len(lines). PowerPoint breaks at spaces, so ceil(len/cols)
    undercounts; this is the same greedy fill it does."""
    n = 0
    for ln in lines:
        cur, cnt = 0, 1
        for word in ln.split(" "):
            add = len(word) if cur == 0 else len(word) + 1
            if cur + add <= cols:
                cur += add
            else:
                if cur:
                    cnt += 1
                    cur = 0
                while len(word) > cols:
                    cnt += 1
                    word = word[cols:]
                cur = len(word)
        n += cnt
    return n


def code_height(w, lines, size=11.5, title=None):
    """Card height codeblock will use at this size."""
    lh = 0.245 if size >= 12 else (0.215 if size >= 11 else 0.19)
    return _wrapped(lines, code_cols(w, size)) * lh + 0.46 + (0.28 if title else 0)


def code_fit(w, lines, size=11.5, title=None, max_h=None):
    """(size, height) for a codeblock: the largest size that fits max_h.

    Stepping the size down also widens the line in characters, so it removes wrapped lines
    as well as shortening them. Callers that position the block must measure with this and
    never with a line-height formula of their own - two formulas is how the card and its
    contents end up disagreeing.
    """
    for z in (size,) + tuple(x for x in CODE_STEPS if x < size):
        h = code_height(w, lines, z, title)
        if max_h is None or h <= max_h:
            return z, h
    return z, h


def fit_size(text, width_in, max_pt, min_pt, mono=False, bold=False):
    """The largest font size at which the longest WORD in `text` still fits `width_in`.

    A six-node flow leaves each box about 1.45 inches wide, and PowerPoint breaks a word that
    does not fit rather than shrinking it, so "spoolss RPC coercion" rendered as "coercio / n".
    Sizing to the longest word instead keeps real API names and tool names intact.
    """
    per = 0.60 if mono else (0.58 if bold else 0.52)   # width of one char, in ems
    longest = max((len(word) for word in str(text).split()), default=1)
    return max(min_pt, min(max_pt, (width_in * 72.0) / (longest * per)))


# ---------------------------------------------------------------- online video
# Poster frames are committed beside the lessons, so a build needs no network and the host
# never writes into its own installed tree. `python3 deckgen.py --posters` fills it.
POSTERS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "content", "posters")


def youtube_embed(vid, start, end):
    """The URL PowerPoint itself stores for an online video: the embed player, not the page."""
    return (f"https://www.youtube.com/embed/{vid}?start={start}&end={end}"
            f"&rel=0&feature=oembed")


def youtube_link(vid, start):
    return f"https://youtu.be/{vid}?t={start}"


def fetch_poster(vid):
    """YouTube's thumbnail for `vid`, cropped to 16:9, as JPEG bytes; None if unreachable."""
    from PIL import Image
    for name in ("maxresdefault", "hqdefault"):
        try:
            with urllib.request.urlopen(f"https://i.ytimg.com/vi/{vid}/{name}.jpg",
                                        timeout=8) as reply:
                data = reply.read()
        except OSError:
            continue
        img = Image.open(io.BytesIO(data)).convert("RGB")
        w, h = img.size
        tall = w * 9 // 16
        top = max(0, (h - tall) // 2)
        out = io.BytesIO()
        img.crop((0, top, w, top + tall)).save(out, "JPEG", quality=88)
        return out.getvalue()
    return None


def stand_in_poster():
    """A plain dark frame with a play mark, for a build that has neither cache nor network."""
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (1280, 720), (0x1C, 0x20, 0x26))
    ImageDraw.Draw(img).polygon([(560, 270), (560, 450), (740, 360)], fill=(0xC9, 0xB4, 0x7E))
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def poster(vid):
    path = os.path.join(POSTERS, f"{vid}.jpg")
    if os.path.exists(path):
        return path
    data = fetch_poster(vid) or stand_in_poster()
    return io.BytesIO(data)


# A PowerPoint online video: a picture whose videoFile links to the YouTube embed URL by an
# external relationship. It is the shape PowerPoint writes itself for Insert > Online Video,
# minus p14:media, which only ever points at a video file embedded in the package.
VIDEO_PIC = (
    "<p:pic %s>"
    "<p:nvPicPr>"
    "<p:cNvPr id=\"%%d\" name=\"Online Media %%d\" title=%%s>"
    "<a:hlinkClick r:id=\"\" action=\"ppaction://media\"/>"
    "</p:cNvPr>"
    "<p:cNvPicPr><a:picLocks noChangeAspect=\"1\"/></p:cNvPicPr>"
    "<p:nvPr><a:videoFile r:link=\"%%s\"/></p:nvPr>"
    "</p:nvPicPr>"
    "<p:blipFill><a:blip r:embed=\"%%s\"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>"
    "<p:spPr><a:xfrm><a:off x=\"%%d\" y=\"%%d\"/><a:ext cx=\"%%d\" cy=\"%%d\"/></a:xfrm>"
    "<a:prstGeom prst=\"rect\"><a:avLst/></a:prstGeom></p:spPr>"
    "</p:pic>" % nsdecls("a", "p", "r"))


# ---------------------------------------------------------------- animation
# Click-by-click builds and a fade between slides, written the way PowerPoint writes them
# itself: each step is the built-in Fade entrance (preset 10) in the slide's main sequence,
# and every text shape that builds gets a p:bldP so PowerPoint knows how it builds. A slide
# that builds starts with only its frame showing; the presenter's click is the next idea.
FADE_MS = 400


def _target(spid, para):
    if para is None:
        return f'<p:spTgt spid="{spid}"/>'
    return (f'<p:spTgt spid="{spid}"><p:txEl><p:pRg st="{para}" end="{para}"/></p:txEl>'
            '</p:spTgt>')


def _fade_in(ids, spid, para, node):
    """One Fade entrance on a shape, or on one paragraph of it."""
    tgt = _target(spid, para)
    effect, show, fade = next(ids), next(ids), next(ids)
    return (f'<p:par><p:cTn id="{effect}" presetID="10" presetClass="entr" presetSubtype="0" '
            f'fill="hold" grpId="0" nodeType="{node}">'
            '<p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst>'
            f'<p:set><p:cBhvr><p:cTn id="{show}" dur="1" fill="hold"><p:stCondLst>'
            '<p:cond delay="0"/></p:stCondLst></p:cTn>'
            f'<p:tgtEl>{tgt}</p:tgtEl><p:attrNameLst><p:attrName>style.visibility</p:attrName>'
            '</p:attrNameLst></p:cBhvr><p:to><p:strVal val="visible"/></p:to></p:set>'
            f'<p:animEffect transition="in" filter="fade"><p:cBhvr><p:cTn id="{fade}" '
            f'dur="{FADE_MS}"/><p:tgtEl>{tgt}</p:tgtEl></p:cBhvr></p:animEffect>'
            '</p:childTnLst></p:cTn></p:par>')


def _click(ids, targets):
    """One click: the first target on the click, the rest with it."""
    outer, inner = next(ids), next(ids)
    effects = "".join(_fade_in(ids, spid, para, "clickEffect" if k == 0 else "withEffect")
                      for k, (spid, para) in enumerate(targets))
    return (f'<p:par><p:cTn id="{outer}" fill="hold"><p:stCondLst><p:cond delay="indefinite"/>'
            f'</p:stCondLst><p:childTnLst><p:par><p:cTn id="{inner}" fill="hold"><p:stCondLst>'
            f'<p:cond delay="0"/></p:stCondLst><p:childTnLst>{effects}</p:childTnLst></p:cTn>'
            '</p:par></p:childTnLst></p:cTn></p:par>')


def _write_builds(slide, clicks):
    """Put `clicks` - lists of (shape, paragraph or None) - into the slide's main sequence.

    A slide may already carry a timing tree: an online video adds its media node there. The
    main sequence goes beside it, numbered after whatever ids are already taken.
    """
    sld = slide._element
    timing = sld.find(qn("p:timing"))
    if timing is None:
        timing = parse_xml(
            f'<p:timing {nsdecls("p")}><p:tnLst><p:par><p:cTn id="1" dur="indefinite" '
            'restart="never" nodeType="tmRoot"><p:childTnLst/></p:cTn></p:par></p:tnLst>'
            '</p:timing>')
        ext = sld.find(qn("p:extLst"))
        if ext is not None:
            ext.addprevious(timing)
        else:
            sld.append(timing)
    taken = [int(v) for v in timing.xpath(".//p:cTn/@id")]
    ids = itertools.count(max(taken) + 1)
    seq_id = next(ids)
    body = "".join(_click(ids, [(shape.shape_id, para) for shape, para in group])
                   for group in clicks)
    seq = parse_xml(
        f'<p:seq {nsdecls("p")} concurrent="1" nextAc="seek"><p:cTn id="{seq_id}" '
        f'dur="indefinite" nodeType="mainSeq"><p:childTnLst>{body}</p:childTnLst></p:cTn>'
        '<p:prevCondLst><p:cond evt="onPrev" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl>'
        '</p:cond></p:prevCondLst><p:nextCondLst><p:cond evt="onNext" delay="0"><p:tgtEl>'
        '<p:sldTgt/></p:tgtEl></p:cond></p:nextCondLst></p:seq>')
    timing.xpath("./p:tnLst/p:par/p:cTn/p:childTnLst")[0].insert(0, seq)

    builds = {}
    for group in clicks:
        for shape, para in group:
            if shape._element.tag == qn("p:sp"):
                builds[shape.shape_id] = "p" if para is not None else "whole"
    if builds:
        entries = "".join(
            f'<p:bldP spid="{spid}" grpId="0" build="p"/>' if how == "p"
            else f'<p:bldP spid="{spid}" grpId="0" animBg="1"/>'
            for spid, how in builds.items())
        timing.xpath("./p:tnLst")[0].addnext(parse_xml(f'<p:bldLst {nsdecls("p")}>{entries}</p:bldLst>'))


def _fade_between(slide):
    sld = slide._element
    if sld.find(qn("p:transition")) is not None:
        return
    transition = parse_xml(f'<p:transition {nsdecls("p")} spd="med"><p:fade/></p:transition>')
    after = sld.find(qn("p:timing"))
    if after is None:
        after = sld.find(qn("p:extLst"))
    if after is not None:
        after.addprevious(transition)
    else:
        sld.append(transition)


class Deck:
    def __init__(self, template, footer_left):
        self.prs = Presentation(template)
        self.master = self.prs.slide_masters[1]      # master with the Cyber Team mark
        self.L = {l.name: l for l in self.master.slide_layouts}
        self.footer_left = footer_left
        self.n = 0
        self._builds = {}

    def reveal(self, s, *shapes, by_paragraph=False):
        """Hold `shapes` back until the presenter's next click.

        Several shapes appear together on one click. by_paragraph gives each paragraph of
        each text shape its own click instead: a bullet list read one point at a time.
        """
        clicks = self._builds.setdefault(id(s._element), (s, []))[1]
        if by_paragraph:
            for shape in shapes:
                clicks.extend([(shape, i)] for i in range(len(shape.text_frame.paragraphs)))
        elif shapes:
            clicks.append([(shape, None) for shape in shapes])

    # -- slide scaffolding -------------------------------------------------
    def _new(self, layout_name="Title Only", title=None, numbered=True):
        s = self.prs.slides.add_slide(self.L[layout_name])
        # strip inherited footer/date/number placeholders; we draw our own
        for ph in list(s.placeholders):
            if ph.placeholder_format.idx != 0:
                ph._element.getparent().remove(ph._element)
        if title is not None and 0 in [p.placeholder_format.idx for p in s.placeholders]:
            t = s.placeholders[0]
            t.left, t.top = Inches(6.45), Inches(0.06)
            t.width, t.height = Inches(5.32), Inches(1.10)
            tf = t.text_frame
            tf.word_wrap = True
            tf.auto_size = MSO_AUTO_SIZE.NONE
            tf.vertical_anchor = MSO_ANCHOR.MIDDLE
            p = tf.paragraphs[0]
            p.alignment = PP_ALIGN.RIGHT
            r = p.add_run()
            r.text = title
            n = len(title)
            r.font.size = Pt(21 if n <= 24 else (18 if n <= 33 else 15.5))
            r.font.bold = True
            r.font.italic = True
            r.font.name = HEAD
            r.font.color.rgb = WHITE
        elif title is None and 0 in [p.placeholder_format.idx for p in s.placeholders]:
            ph = s.placeholders[0]
            ph._element.getparent().remove(ph._element)
        if numbered:
            self.n += 1
            self._footer(s, self.n)
        return s

    def _footer(self, s, num):
        b = s.shapes.add_textbox(Inches(ML), Inches(7.02), Inches(9.0), Inches(0.34))
        tf = _tf(b)
        tf.margin_left = 0
        _para(tf, self.footer_left, 9, MUTED, first=True, space_after=0)
        b2 = s.shapes.add_textbox(Inches(11.7), Inches(7.02), Inches(1.1), Inches(0.34))
        tf2 = _tf(b2)
        tf2.margin_right = 0
        _para(tf2, str(num), 9, MUTED, bold=True, align=PP_ALIGN.RIGHT, first=True,
              space_after=0)

    # -- primitives --------------------------------------------------------
    def card(self, s, x, y, w, h, fill=PAPER, line=LINE, radius=True, line_w=0.75):
        shp = s.shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE,
            Inches(x), Inches(y), Inches(w), Inches(h))
        if radius:
            shp.adjustments[0] = 0.06
        if fill is None:
            shp.fill.background()
        else:
            shp.fill.solid()
            shp.fill.fore_color.rgb = fill
        if line is None:
            shp.line.fill.background()
        else:
            shp.line.color.rgb = line
            shp.line.width = Pt(line_w)
        shp.shadow.inherit = False
        tf = shp.text_frame
        tf.word_wrap = True
        tf.auto_size = MSO_AUTO_SIZE.NONE
        return shp

    def text(self, s, x, y, w, h):
        b = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        return b, _tf(b)

    def eyebrow(self, s, x, y, w, label, color=DKGOLD, size=10.5):
        b, tf = self.text(s, x, y, w, 0.26)
        tf.margin_left = 0
        _para(tf, label.upper(), size, color, bold=True, first=True, space_after=0)
        return b

    def bullets(self, s, x, y, w, h, items, size=15, color=INK, gap=7, marker=True,
                mcolor=None, middle=False, numbered=False, hang=None):
        b, tf = self.text(s, x, y, w, h)
        tf.margin_left = 0
        if middle:
            tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        mcolor = mcolor or DKGOLD
        if hang is None:
            hang = 0.34 if numbered else 0.20
        for i, it in enumerate(items):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.space_before = Pt(0)
            p.space_after = Pt(gap)
            p.line_spacing = 0.95
            if marker or numbered:
                r0 = p.add_run()
                r0.text = f"{i+1}.  " if numbered else "-  "
                r0.font.size = Pt(size)
                r0.font.bold = True
                r0.font.name = MONO if numbered else BODY
                r0.font.color.rgb = mcolor
                _hang(p, hang)
            r = p.add_run()
            r.text = it
            r.font.size = Pt(size)
            r.font.name = BODY
            r.font.color.rgb = color
        return b

    def codeblock(self, s, x, y, w, lines, size=11.5, title=None, max_h=None):
        size, h = code_fit(w, lines, size, title, max_h)
        shp = self.card(s, x, y, w, h, fill=CODEBG, line=None)
        tf = shp.text_frame
        tf.margin_left = Inches(0.16)
        tf.margin_right = Inches(0.10)
        tf.margin_top = Inches(0.14)
        tf.margin_bottom = Inches(0.12)
        first = True
        if title:
            _para(tf, title.upper(), 9.5, CODEAC, bold=True, font=BODY, first=True,
                  space_after=5)
            first = False
        for ln in lines:
            _para(tf, ln, size, CODEFG, font=MONO, first=first, space_after=1,
                  line_spacing=0.92)
            first = False
        return shp, h

    def note_card(self, s, x, y, w, h, label, body, accent=DKGOLD,
                  fill=RGBColor(0xF7, 0xF1, 0xE4), size=12.5):
        shp = self.card(s, x, y, w, h, fill=fill, line=RGBColor(0xE2, 0xD6, 0xBB))
        tf = shp.text_frame
        tf.margin_left = Inches(0.16)
        tf.margin_right = Inches(0.14)
        tf.margin_top = Inches(0.10)
        tf.margin_bottom = Inches(0.08)
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        _para(tf, label.upper(), 9.5, accent, bold=True, first=True, space_after=3)
        _para(tf, body, size, INK, space_after=0, line_spacing=0.95)
        return shp

    def band(self, s, x, y, w, h, text, fill=NAVY, color=WHITE, size=13, bold=True):
        shp = self.card(s, x, y, w, h, fill=fill, line=None)
        tf = shp.text_frame
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf.margin_left = Inches(0.18)
        tf.margin_right = Inches(0.14)
        _para(tf, text, size, color, bold=bold, first=True, space_after=0)
        return shp

    def online_video(self, s, x, y, w, h, vid, start, end, title):
        """Embed a YouTube clip that plays inside PowerPoint, from `start` to `end` seconds."""
        part = s.part
        video = part.relate_to(youtube_embed(vid, start, end), RT.VIDEO, is_external=True)
        _, image = part.get_or_add_image_part(poster(vid))
        shapes = s.shapes
        sid = shapes._next_shape_id
        pic = parse_xml(VIDEO_PIC % (sid, sid, quoteattr(title), video, image,
                                     Inches(x), Inches(y), Inches(w), Inches(h)))
        shapes._spTree.append(pic)
        shapes._add_video_timing(pic)
        return pic

    def link(self, s, x, y, w, label, url, size=10.5):
        """One line of text that opens `url` - the way to the clip when playback is not there."""
        b, tf = self.text(s, x, y, w, 0.28)
        tf.margin_left = 0
        p = tf.paragraphs[0]
        r = p.add_run()
        r.text = label
        r.font.size = Pt(size)
        r.font.name = BODY
        r.font.color.rgb = MUTED
        r2 = p.add_run()
        r2.text = url.removeprefix("https://")
        r2.font.size = Pt(size)
        r2.font.name = MONO
        r2.font.color.rgb = DKGOLD
        r2.hyperlink.address = url
        return b

    def notes(self, s, text):
        s.notes_slide.notes_text_frame.text = text

    def save(self, path):
        for slide in self.prs.slides:
            _fade_between(slide)
        for slide, clicks in self._builds.values():
            if not clicks:
                continue
            _write_builds(slide, clicks)
            hint = (f"BUILDS: this slide reveals in {len(clicks)} click"
                    f"{'' if len(clicks) == 1 else 's'}. Ask before you click.")
            frame = slide.notes_slide.notes_text_frame
            frame.text = (frame.text + "\n\n" + hint) if frame.text else hint
        self.prs.save(path)


def cache_posters():
    """Fetch and keep the poster frame of every video any lesson embeds."""
    import glob
    from lessondata import load_lesson, lesson_videos
    os.makedirs(POSTERS, exist_ok=True)
    for path in sorted(glob.glob(os.path.join(os.path.dirname(POSTERS), "*.py"))):
        for video in lesson_videos(load_lesson(os.path.basename(path)[:-3])):
            target = os.path.join(POSTERS, f"{video['id']}.jpg")
            if os.path.exists(target):
                continue
            data = fetch_poster(video["id"])
            if data:
                with open(target, "wb") as handle:
                    handle.write(data)
                print(f"cached   {video['id']}  {video['title']}")
            else:
                print(f"MISSING  {video['id']}  {video['title']} - no network; builds use a stand-in")


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["--posters"]:
        cache_posters()
    else:
        raise SystemExit("usage: python3 deckgen.py --posters")
