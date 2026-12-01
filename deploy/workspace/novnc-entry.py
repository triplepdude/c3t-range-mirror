#!/usr/bin/env python3
"""Give noVNC an entry page with no inline script.

vnc.html starts noVNC from a <script type="module"> written into the page. The edge serves
the desktop under a Content-Security-Policy that allows script from this origin and refuses
inline script, which is the policy worth having, so the module is lifted out into a file of
its own and c3t.html is vnc.html pointing at that file. Done at image build from whatever
noVNC the image installed, so it follows the package; if the page ever changes shape this
fails the build rather than shipping a desktop that loads and does nothing.
"""
import pathlib
import re
import sys

root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else '/usr/share/novnc')
page = (root / 'vnc.html').read_text()
inline = re.findall(r'<script type="module">(.*?)</script>', page, re.S)
if len(inline) != 1:
    sys.exit(f'expected one inline module in vnc.html, found {len(inline)}')
(root / 'c3t-start.js').write_text(inline[0])
entry = page.replace('<script type="module">' + inline[0] + '</script>',
                     '<script type="module" crossorigin="anonymous" src="c3t-start.js"></script>')
if re.search(r'<script(?![^>]*\bsrc=)[^>]*>', entry):
    sys.exit('c3t.html still carries an inline script')
(root / 'c3t.html').write_text(entry)
print(f'c3t.html written; {len(inline[0])} bytes of start-up moved to c3t-start.js')
