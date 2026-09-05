"""One colour policy for the CLI: readable markers survive redirected output."""
import os
import sys

PALETTE = {'accent':('#BF9A6A',137),'ok':('#5FBF7F',78),'fail':('#E05252',203),
           'warning':('#D9A441',214),'muted':('#8A8A8A',245),'black':('#FFFFFF',231),
           'gold':('#B8860B',178),'grey':('#8FA0B0',109),'red':('#D14B4B',160)}

def supports_colour(mode='auto', stream=None):
    if mode=='never':
        return False
    if mode=='always':
        return True
    return 'NO_COLOR' not in os.environ and os.getenv('TERM')!='dumb' and (stream or sys.stdout).isatty()

def colour(text, style='accent', mode='auto'):
    if not supports_colour(mode):
        return str(text)
    if style=='heading':
        return '\033[1m'+str(text)+'\033[0m'
    hex_value,index = PALETTE[style]
    if os.getenv('COLORTERM') in ('truecolor','24bit'):
        channels = [str(int(hex_value[i:i+2],16)) for i in (1,3,5)]
        code = '38;2;'+';'.join(channels)
    else:
        code = f'38;5;{index}'
    if style=='black':
        code = '1;'+code
    return f'\033[{code}m{text}\033[0m'
