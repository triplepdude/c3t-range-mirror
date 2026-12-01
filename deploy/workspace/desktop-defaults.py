#!/usr/bin/env python3
"""Refuse an image whose desktop would greet a cadet with a dialog or a black screen.

Both happened on the first real desktop, and neither is visible until somebody looks at one.

The panel. Every plugin the panel configuration names has to be installed, or XFCE asks
the cadet whether to remove it. The same goes for a launcher pointing at an application
that is not there, which draws as an empty square that does nothing.

The wallpaper. With no choice recorded, xfdesktop draws one file, and it is not the one
Kali's settings name: those settings are for an older xfdesktop and are ignored. If the
file is missing the desktop is black.
"""
import pathlib
import re
import sys

XDG = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else '/etc/xdg/xfce4')
PLUGINS = pathlib.Path(sys.argv[2] if len(sys.argv) > 2 else '/usr/share/xfce4/panel/plugins')
APPLICATIONS = pathlib.Path(sys.argv[3] if len(sys.argv) > 3 else '/usr/share/applications')
BACKDROP = pathlib.Path(sys.argv[4] if len(sys.argv) > 4 else '/usr/share/images/desktop-base/default')

panel = (XDG / 'panel/default.xml').read_text()
named = set(re.findall(r'<property name="plugin-\d+" type="string" value="([a-z0-9-]+)"', panel))
installed = {path.stem for path in PLUGINS.glob('*.desktop')}
missing = sorted(named - installed)
if missing:
    sys.exit('the panel names plugins that are not installed: ' + ', '.join(missing))
launchers = set(re.findall(r'<value type="string" value="([^"]+\.desktop)"', panel))
absent = sorted(name for name in launchers if not (APPLICATIONS / name).is_file())
if absent:
    sys.exit('the panel launches applications that are not installed: ' + ', '.join(absent))
if not BACKDROP.is_file() or BACKDROP.stat().st_size < 10000:
    sys.exit(f'{BACKDROP} is not a picture; the desktop would come up black')
print(f'panel: {len(named)} kinds of plugin and {len(launchers)} launchers, all present; '
      f'backdrop {BACKDROP.resolve().name}')
