#!/usr/bin/env python3
"""Make the invented internet the OSINT lab is worked against, the same bytes every time.

    python3 labs/osint/build.py

Nothing a cadet touches tonight is real, so all of it has to be made: a ferry company, the
five people on its staff page, the sites that mention them, the registry and the name
server that answer for their domains, a certificate log, a paste, and four photographs with
the metadata a camera writes. This file is the only place any of it is decided. It writes:

    files/README.txt          the letter of authority a cadet is handed
    target/box/sites/         every page of every site, one file a page, by host name
    target/box/data/          what the search engine, WHOIS, DNS, the certificate log and
                              the history site answer from, as JSON
    target/box/sites/.../*.jpg   the photographs, written by the JPEG and Exif code below

Standard library only, integer arithmetic only where a byte depends on it, no clock and no
random module: run it twice and `git status` is clean. The answers in lab.yml are the
constants at the top of this file. Change one here, change it there, and
`sudo c3tctl lab prove osint` says so if the two disagree.

    python3 labs/osint/build.py --answers     what each task's answer is, from this file
"""
import hashlib
import html
import json
from pathlib import Path
import re
import shutil
import struct
import sys
import zlib

HERE = Path(__file__).resolve().parent
FILES, BOX = HERE / 'files', HERE / 'target/box'
SITES, DATA = BOX / 'sites', BOX / 'data'

# --------------------------------------------------------------------------- the company

COMPANY = 'Tarnwick Ferries'
DOMAIN = 'tarnwick.example'
WWW = 'www.' + DOMAIN
STAFF = [
    # first, last, role, handle on the forum, the line under the name
    ('Maren', 'Oskarby', 'Managing Director', 'maren_o',
     'Joined as a deckhand in 1991 and has run the company since 2009.'),
    ('Tobin', 'Achterberg', 'Fleet Engineer', 'twostroke',
     'Keeps three boats and eleven engines honest.'),
    ('Ines', 'Varrow', 'Crewing and People Lead', 'ivarrow',
     'Writes the rota and hires the people on it.'),
    ('Dariusz', 'Pellan', 'Harbour Systems Administrator', 'saltpixel',
     'Looks after the booking system, the ticket gates and everything with a cable. '
     'Usually behind a camera when a boat is launched.'),
    ('Wren', 'Castellane', 'Press and Communications Officer', 'wrencast',
     'The voice on the quay loudspeaker and the name on every press release.'),
]
ADMIN_ROLE = 'Harbour Systems Administrator'


def mailbox(first, last):
    """The company's one rule for an address: first initial, a dot, the surname."""
    return f'{first[0].lower()}.{last.lower()}@{DOMAIN}'


CREWING = next(person for person in STAFF if person[1] == 'Varrow')
ADMIN = next(person for person in STAFF if person[2] == ADMIN_ROLE)
ADMIN_MAIL = mailbox(ADMIN[0], ADMIN[1])                           # task 1
HANDLE = ADMIN[3]                                                  # task 8
PERSONAL_MAIL = 'longshore77@postbuoy.example'                     # task 2, and the pivot
EXTRA_NS = 'ns-old.' + DOMAIN                                      # task 3
HIDDEN_HOST = 'crewroom.' + DOMAIN                                 # task 5; its page is task 6
OLD_HOST = 'staging.' + DOMAIN                                     # task 10; its page is task 11
OLD_ADDRESS, NEW_ADDRESS = '198.51.100.14', '203.0.113.80'
SECOND_DOMAIN = 'gullroost.example'                                # task 12 goes through it
MIRROR_HOST = 'rota-mirror.' + SECOND_DOMAIN
HOME_SERVER = '198.51.100.53'                                      # one machine under a desk
SHARE_DIR, SHARE_FILE = '/ops-share/', 'crew-rota-spring-2027.csv'     # task 7
CAMERA_MAKE, CAMERA_MODEL = 'Halcyard', 'H5 Mariner'               # task 4
CAPTION = 'First light at the new berth'
NEW_PORT = 'Vennholm'                                              # task 9
SHOT_FROM = (-41.3718, -19.5471)                                   # where the camera stood
DEPLOY_USER = 'deploy'
# Where the runner plants each flag. Under /tmp because the box's filesystem is read-only
# and /tmp is the one place in it that can be written.
FLAGS = {name: f'/tmp/flags/{name}' for name in ('crewroom', 'rota', 'staging', 'mirror')}

# Every port on the coast: name, the position of its light, and how the light is painted.
# The coast is a patch of open South Atlantic, so no real place is anywhere near it.
# Three rows are there to catch a careless reading of the photograph's position:
#   Brackmouth  is where 41 deg 22' 18" lands if it is read as 41.2218 and not converted
#   Eastrill    has the right latitude to two places and the wrong longitude
#   Pikesund    has the right longitude to two places and the wrong latitude
PORTS = [
    ('Brackmouth', -41.2221, -19.3246, 'Red tower, white lantern'),
    ('Carrowby', -41.1034, -19.1582, 'Yellow tower, black lantern'),
    ('Dunnow', -41.2588, -19.3901, 'Green tower'),
    ('Eastrill', -41.3704, -19.4466, 'White tower, red lantern, no bands'),
    ('Fenmouth', -41.1490, -19.2217, 'Black and white chequered tower'),
    ('Grinnock', -41.1876, -19.2760, 'Red tower, one white band'),
    ('Hollstrand', -41.7519, -19.9930, 'White tower, green lantern'),
    ('Kessing', -41.4733, -19.6689, 'Red and white striped tower, vertical stripes'),
    ('Lorrow', -41.5460, -19.7012, 'Yellow tower, two black bands'),
    ('Marlby', -41.5022, -19.7334, 'Lattice mast, no tower'),
    ('Midhaven', -41.6235, -19.8344, 'White tower, one green band'),
    ('Norrick', -41.6608, -19.8901, 'Black tower, yellow lantern'),
    ('Orlet', -41.7052, -19.9467, 'Red tower, two white bands'),
    ('Ostrey', -41.5871, -19.7790, 'Grey stone tower, unpainted'),
    ('Pikesund', -41.3185, -19.5460, 'White tower, three red bands'),
    ('Quenmouth', -41.7986, -20.0475, 'Green tower, white lantern'),
    ('Rasker', -41.8423, -20.0918, 'White tower, one red band'),
    ('Skellhaven', -41.4390, -19.6105, 'Black tower, one white band'),
    ('Stennow', -41.8890, -20.1406, 'Grey stone tower, white lantern'),
    ('Tarnwick', -41.3066, -19.4120, 'White tower, one black band'),
    ('Thornsund', -41.9244, -20.1873, 'Red lattice mast'),
    ('Ullow', -41.0611, -19.1049, 'White tower, black lantern, no bands'),
    (NEW_PORT, -41.3712, -19.5480, 'White tower, two red bands'),
    ('Wexby', -41.4127, -19.5832, 'Yellow tower, one red band'),
]
SERVED = ('Tarnwick', 'Brackmouth', 'Dunnow', 'Eastrill', 'Skellhaven', 'Marlby')

# Who lives where on the invented internet. Documentation ranges only: none of these
# addresses routes anywhere, on the range or off it.
ADDRESS = {
    DOMAIN: NEW_ADDRESS, WWW: NEW_ADDRESS, 'booking.' + DOMAIN: '203.0.113.81',
    HIDDEN_HOST: '203.0.113.82', OLD_HOST: OLD_ADDRESS, EXTRA_NS: HOME_SERVER,
    SECOND_DOMAIN: HOME_SERVER, 'www.' + SECOND_DOMAIN: HOME_SERVER, 'ns.' + SECOND_DOMAIN: HOME_SERVER,
    MIRROR_HOST: HOME_SERVER,
    'trawl.example': '192.0.2.10', 'certwake.example': '192.0.2.20', 'dnsattic.example': '192.0.2.30',
    'pastedock.example': '192.0.2.40', 'lensdrift.example': '192.0.2.50', 'www.lensdrift.example': '192.0.2.50',
    'lensdrift-cdn.example': '192.0.2.52',
    'ostrelports.example': '192.0.2.60', 'ostrelcourier.example': '192.0.2.70',
    'quayboard.example': '192.0.2.80', 'deckhands.example': '192.0.2.90',
    'mx1.mailquay.example': '192.0.2.101', 'mx2.mailquay.example': '192.0.2.102', 'mailquay.example': '192.0.2.100',
    'ns1.brinehost.example': '192.0.2.111', 'ns2.brinehost.example': '192.0.2.112', 'brinehost.example': '192.0.2.110',
    'postbuoy.example': '192.0.2.120', 'namewharf.example': '192.0.2.130',
}

# What the first page a cadet meets lists: the sites everybody on this internet knows.
PUBLIC = [
    ('trawl.example', 'Trawl, a search engine'),
    ('certwake.example', 'Certwake, a search of the certificate transparency log'),
    ('dnsattic.example', 'DNS Attic: old DNS answers, and WHOIS records by e-mail address'),
    ('pastedock.example', 'Pastedock, a paste site'),
    ('lensdrift.example', 'Lensdrift, a photo-sharing site'),
    ('quayboard.example', 'Quayboard, the coast\'s forum'),
    ('ostrelports.example', 'the Ostrel Coast harbour board'),
    (WWW, f'{COMPANY}, the company this is all about'),
]
NOT_REAL = 'Part of the C3T OSINT lab. Nobody and nothing on this page exists.'
RESULTS_SHOWN = 6


class Noise:
    """A generator of our own, so no byte here depends on which Python made it."""

    def __init__(self, seed):
        self.state = seed & 0x7fffffff or 1

    def next(self, below):
        self.state = (self.state * 1103515245 + 12345) & 0x7fffffff
        return (self.state >> 8) % below

    def pick(self, choices, count):
        return ''.join(choices[self.next(len(choices))] for _ in range(count))


_secret = Noise(20270304)
DEPLOY_PASSWORD = '-'.join(_secret.pick('abcdefghjkmnpqrstuvwxyz23456789', 4) for _ in range(4))

# --------------------------------------------------------------------------- pages

PAGES = {}       # (host, url path) -> bytes
CORPUS = []      # what the search engine has read


def text_of(markup):
    """A page as a search engine reads it: no tags, one space between words."""
    markup = re.sub(r'<!--.*?-->', ' ', markup, flags=re.S)
    return ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', markup)).split())


def put(host, path, body):
    assert (host, path) not in PAGES, (host, path)
    PAGES[(host, path)] = body if isinstance(body, bytes) else body.encode('ascii')


def kind_of(path):
    leaf = path.rsplit('/', 1)[-1]
    return leaf.rsplit('.', 1)[-1].lower() if '.' in leaf else 'html'


def index(host, path, title, text, weight):
    """Let the search engine know a page. `text` None is an address it was told not to read."""
    CORPUS.append({'url': f'http://{host}{path}', 'host': host, 'path': path, 'title': title,
                   'text': text, 'filetype': kind_of(path), 'weight': weight})


def page(host, path, title, body, nav='', weight=None, heading=None):
    """One HTML page, and its entry in the search engine if it has a weight."""
    put(host, path, f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{title}</title>
</head>
<body>
{nav}<h1>{heading or title}</h1>
{body.strip()}
<hr>
<p><small>{NOT_REAL}</small></p>
</body>
</html>
''')
    if weight is not None:
        index(host, path, title, text_of(f'<h1>{heading or title}</h1>{body}'), weight)


def table(head, rows):
    out = ['<table>', '<tr>' + ''.join(f'<th>{cell}</th>' for cell in head) + '</tr>']
    out += ['<tr>' + ''.join(f'<td>{cell}</td>' for cell in row) + '</tr>' for row in rows]
    return '\n'.join(out + ['</table>'])


def paragraphs(*lines):
    return '\n'.join(f'<p>{line}</p>' for line in lines)


def company_site():
    nav = ('<p>' + ' | '.join(f'<a href="{href}">{name}</a>' for name, href in (
        ('Home', '/'), ('Routes', '/routes'), ('Staff', '/staff'), ('Careers', '/careers'),
        ('Press', '/press'), ('Contact', '/contact'), ('Book online', f'http://booking.{DOMAIN}/'))) + '</p>\n')
    page(WWW, '/', COMPANY, paragraphs(
        'Three boats, six ports, and the first sailing on time since 1974.',
        'We carry people, vans and the post between Tarnwick and the ports of the Ostrel Coast, every '
        'day the weather allows.',
        '<b>This spring:</b> a seventh port joins the timetable. '
        '<a href="/press/new-berth">Read the announcement.</a>',
        'Sailing today? See the <a href="/routes">routes and crossing times</a>, or '
        f'<a href="http://booking.{DOMAIN}/">book online</a>.'), nav, weight=10)
    page(WWW, '/routes', f'Routes and crossing times - {COMPANY}', table(
        ('Route', 'Crossing', 'Boat'),
        [('Tarnwick - Brackmouth', '40 minutes', 'MV Ostrel Star'),
         ('Tarnwick - Dunnow', '25 minutes', 'MV Ostrel Star'),
         ('Tarnwick - Eastrill - Skellhaven', '1 hour 50 minutes', 'MV Harrier'),
         ('Tarnwick - Marlby', '2 hours 30 minutes', 'MV Petrel')]) + '\n' + paragraphs(
        'A seventh port joins the timetable on 18 March 2027. We will say which at the launch.',
        'The spring timetable to print: '
        '<a href="/files/timetable-spring-2027.pdf">timetable-spring-2027.pdf</a>.',
        'Every port on the coast, with its position and the light to steer for, is listed by the '
        'harbour board at <a href="http://ostrelports.example/ports">ostrelports.example/ports</a>.'),
        nav, weight=8, heading='Routes and crossing times')
    page(WWW, '/staff', f'Staff - {COMPANY}', paragraphs(
        f'{COMPANY} is fifty-one people. These five are the ones you are most likely to deal with. '
        'Any of them will answer a question on Quayboard, the coast\'s forum, where they post under '
        'the names shown.') + '\n' + table(
        ('Name', 'Role', 'On Quayboard as', 'About'),
        [(f'{first} {last}', role, handle, about) for first, last, role, handle, about in STAFF]),
        nav, weight=7, heading='The people who run the boats')
    page(WWW, '/careers', f'Careers - {COMPANY}', paragraphs(
        'We are hiring two deckhands and a night engineer for the spring timetable.',
        'Crew work a four-on, three-off rota out of Tarnwick. The rota for each block goes to crew '
        'four weeks ahead.',
        f'To apply, send a covering letter and your sea-service record to our crewing lead, '
        f'{CREWING[0]} {CREWING[1]}, at {mailbox(CREWING[0], CREWING[1])}. Everybody here has an '
        'address like hers, so if you have met one of us on the quay you already know how to write '
        'to them.',
        'We do not use agencies.'), nav, weight=6, heading='Work on the boats')
    page(WWW, '/press', f'Press - {COMPANY}', '<ul>\n'
         '<li>23 February 2027: <a href="/press/new-berth">A seventh port for Tarnwick Ferries</a></li>\n'
         '<li>2 November 2026: <a href="/press/winter-timetable">Winter timetable starts 16 November</a></li>\n'
         '</ul>\n' + paragraphs(f'Press enquiries: Wren Castellane, press@{DOMAIN}.'),
         nav, weight=7, heading='Press')
    page(WWW, '/press/new-berth', f'A seventh port for Tarnwick Ferries - {COMPANY}', paragraphs(
        '23 February 2027',
        'Tarnwick Ferries will open a new berth this spring, the first addition to its routes in '
        'nineteen years.',
        'The berth is built and the linkspan is in. Where it is stays under wraps until the launch '
        'on 18 March 2027, when the first sailing will carry invited guests from Tarnwick.') + f'''
<p><img src="/press/img/new-berth.jpg" width="720" height="480" alt="{CAPTION}"></p>
<p><i>{CAPTION}. Photo: Tarnwick Ferries.</i></p>
<!-- comms checklist item 4: metadata taken off new-berth.jpg before upload (exiftool -all=) -->
''' + paragraphs(
        'Managing Director Maren Oskarby said: "People have guessed for a year. They can guess for '
        'three more weeks."'), nav, weight=6, heading='A seventh port for Tarnwick Ferries')
    page(WWW, '/press/winter-timetable', f'Winter timetable starts 16 November - {COMPANY}', paragraphs(
        '2 November 2026',
        'From 16 November the last sailing from Brackmouth leaves at 1810 and the Marlby boat runs '
        'four days a week.') + '''
<p><img src="/press/img/tarnwick-light.jpg" width="720" height="480" alt="The Tarnwick light on a November evening"></p>
<p><i>The Tarnwick light on a November evening. Photo: Tarnwick Ferries.</i></p>
''' + paragraphs(
        'The winter rota has gone to crew. Passengers will find the new times on the quay boards '
        'and on our routes page.'), nav, weight=4, heading='Winter timetable starts 16 November')
    page(WWW, '/contact', f'Contact - {COMPANY}', paragraphs(
        'Tarnwick Ferries Ltd, 1 Ferry Steps, Tarnwick.',
        f'General enquiries: info@{DOMAIN}. Press: press@{DOMAIN}.',
        'Lost property is kept at the ticket hall for thirty days.'), nav, weight=5, heading='Contact')
    put(WWW, '/robots.txt', f'''# robots.txt for {WWW}
User-agent: *
Disallow: {SHARE_DIR}
Disallow: /press/drafts/
Sitemap: http://{WWW}/sitemap.xml
''')
    listed = ['/', '/routes', '/staff', '/careers', '/press', '/press/new-berth', '/press/winter-timetable',
              '/contact', '/files/timetable-spring-2027.pdf']
    # No xmlns on the urlset: the one a real sitemap carries is a real name, and every name
    # in this lab ends in .example.
    put(WWW, '/sitemap.xml', '<?xml version="1.0" encoding="UTF-8"?>\n<urlset>\n'
        + ''.join(f'  <url><loc>http://{WWW}{path}</loc></url>\n' for path in listed) + '</urlset>\n')
    put(WWW, '/files/timetable-spring-2027.pdf', pdf(
        'Tarnwick Ferries spring timetable 2027', 'w.castellane', 'Tarnwick comms template v3',
        ['Tarnwick Ferries - spring timetable 2027', '', 'Tarnwick - Brackmouth    0630 0810 1210 1640 1810',
         'Tarnwick - Dunnow        0700 0915 1300 1715', 'Tarnwick - Eastrill      0745 1400',
         'Eastrill - Skellhaven    0850 1505', 'Tarnwick - Marlby        0900 (Mon Wed Fri Sat)',
         '', 'A seventh port joins on 18 March. Times to follow.']))
    index(WWW, '/files/timetable-spring-2027.pdf', 'Tarnwick Ferries spring timetable 2027',
          'Tarnwick Ferries spring timetable 2027. Sailings from Tarnwick to Brackmouth, Dunnow, Eastrill, '
          'Skellhaven and Marlby. A seventh port joins on 18 March.', 3)
    # The file task 7 is after. The site asked robots to keep out of its directory, so the
    # search engine holds the address and nothing else, and no word in the file finds it.
    crew = [('J Marrick', 'T Achterberg', 'P Loddon', 'K Varney'), ('S Okonjo', 'R Tallis', 'B Hesk', 'M Dray'),
            ('A Quillon', 'F Norrow', 'P Loddon', 'C Wend'), ('J Marrick', 'R Tallis', 'K Varney', 'L Bracken')]
    boats = ('MV Ostrel Star', 'MV Harrier', 'MV Petrel')
    rows = []
    for day in range(1, 29):
        for number, boat in enumerate(boats):
            rows.append(f'2027-03-{day:02d},{boat},' + ','.join(crew[(day // 4 + number) % len(crew)]))
    put(WWW, SHARE_DIR + SHARE_FILE,
        f'# {COMPANY} ops share. Crew only, do not forward. Export key: @@FLAG:rota@@\n'
        f'# block: spring 2027, 1 MAR to 28 MAR. exported by: {HANDLE}. mirrored nightly to rota-mirror.\n'
        'date,vessel,master,engineer,deckhand_1,deckhand_2\n' + '\n'.join(rows) + '\n')
    index(WWW, SHARE_DIR + SHARE_FILE, '', None, 0)

    page('booking.' + DOMAIN, '/', f'Book a crossing - {COMPANY}', paragraphs(
        'Online booking is closed for maintenance tonight. The ticket hall at Tarnwick opens at 0600.',
        f'<a href="http://{WWW}/routes">Routes and crossing times</a>',
        'Booking desk software: Quaydesk 4.2'), weight=5, heading='Book a crossing')
    page(HIDDEN_HOST, '/', 'Crew room', paragraphs(
        f'{COMPANY} crew noticeboard. This page is for crew and is not linked from the public site.') + '''
<ul>
<li>18 MAR: launch sailing, MV Harrier, invited guests. Crew muster 0530.</li>
<li>Spring rota exports are on the ops share as usual.</li>
<li>Locker keys: see Ines.</li>
</ul>
''' + paragraphs('Crew room token: @@FLAG:crewroom@@'))
    page(OLD_HOST, '/', f'{COMPANY} [STAGING]', paragraphs(
        'This is the old web server, kept as a test copy of the public site since June 2024. '
        'Nothing here is live.', 'Build: 2024-07-02', 'Staging token: @@FLAG:staging@@') + '''
<h2>Access log</h2>
<p>Every request to a Tarnwick host is copied here: when, from where, what for, the answer,
and what asked. The last fifteen:</p>
<pre>
@@VISITORS@@
</pre>''')


def home_server():
    """The administrator's own machine: a second domain, and a copy of work he took home."""
    page(SECOND_DOMAIN, '/', 'gullroost', paragraphs('A private machine. Nothing here is for you.'))
    size = len(PAGES[(WWW, SHARE_DIR + SHARE_FILE)]) / 1024
    page(MIRROR_HOST, '/', 'rota-mirror', paragraphs(
        'Nightly copy of the Tarnwick ops share, so I can read the rota from home. DP') + f'''
<pre>
{SHARE_FILE}    2027-03-01 02:10    {size:.1f}K
crew-rota-winter-2026.csv    2026-11-02 02:10    {size - 0.2:.1f}K
</pre>
''' + paragraphs('Mirror key: @@FLAG:mirror@@'))


PASTES = [
    # id, title, posted, body
    ('b4t9wa', 'fizzbuzz.py', '2027-02-27', 'for n in range(1, 101):\n    print("Fizz" * (n % 3 == 0) + '
     '"Buzz" * (n % 5 == 0) or n)\n'),
    ('h2c7tn', 'tide times feb', '2027-02-03', 'Tarnwick high water, first week of February\n'
     '01 FEB  0412  1638\n02 FEB  0455  1721\n03 FEB  0540  1806\n04 FEB  0628  1855\n'),
    ('z8w4np', 'chowder for 12', '2027-01-29', '3 kg white fish, 1 kg potatoes, 6 leeks, 2 l milk, '
     'butter, bay.\nDo not let it boil once the milk is in.\n'),
    ('k3v9qd', 'radio log', '2027-01-20', '[1904] harrier: brackmouth quay, anyone listening\n'
     '[1905] petrel: go ahead harrier\n[1905] harrier: swell on the north face, tell the morning boat\n'),
    ('q7m2xk', 'deploy.env (old box)', '2027-01-11', '''# deploy.env - web deploy settings for the OLD box
# tarnwick ferries. the old box is the test copy since the move. do not commit this file.
DEPLOY_HOST=''' + OLD_ADDRESS + '''
DEPLOY_PATH=/srv/www/tarnwick
HTTP_AUTH_USER=''' + DEPLOY_USER + '''
HTTP_AUTH_PASS=''' + DEPLOY_PASSWORD + '''
'''),
    ('u6j3fs', 'shift swap', '2026-12-14', 'Can anyone take my 3 JAN early on the Petrel? I will take '
     'any late in the same block. Ask at the ticket hall.\n'),
    ('c9d8lz', 'nmea sample', '2026-12-02', '$GPGGA,075214,4122.308,S,01932.826,W,1,08,0.9,4.2,M,,M,,*5A\n'
     '$GPRMC,075214,A,4122.308,S,01932.826,W,0.0,0.0,200227,,*1C\n'),
    ('m5r1ye', 'packing list', '2026-11-18', 'oilskins, two torches, spare batteries, flask, the good knife\n'),
]
LEAK = 'q7m2xk'


def paste_site():
    host = 'pastedock.example'
    page(host, '/', 'Pastedock', paragraphs(
        'Paste text, get a link. Public pastes are listed here for ninety days.') + '\n' + table(
        ('Paste', 'Title', 'Posted', 'Bytes'),
        [(f'<a href="/p/{ident}">{ident}</a>', html.escape(title), posted, len(body))
         for ident, title, posted, body in PASTES]) + '\n' + paragraphs(
        'A paste as plain text: /raw/ and its name.'), weight=5)
    for ident, title, posted, body in PASTES:
        put(host, f'/raw/{ident}.txt', body)
        shown = f'<p>Posted {posted}. <a href="/raw/{ident}">Raw text</a></p>\n<pre>\n{html.escape(body)}</pre>'
        page(host, f'/p/{ident}', f'{title} - Pastedock', shown, heading=html.escape(title),
             weight=2 if ident in (LEAK, 'h2c7tn', 'u6j3fs') else None)


PHOTOS = [
    # id, file, title, by, uploaded, what is said under it
    (3391, 'IMG_20270220_065214.jpg', CAPTION, HANDLE, '2027-02-20',
     'First light at the new berth. Cannot say where until the launch.',
     [('harbourcat', 'Two bands on that light. I know exactly where you are standing.'),
      (HANDLE, 'Then you know to keep it to yourself until the 18th.')]),
    (3355, 'DSC_0412.jpg', 'Gulls over the mast', 'harbourcat', '2027-01-16',
     'They follow the Marlby boat in every time.', []),
    (3340, 'P3_storm_0119.jpg', 'Storm swell at Skellhaven', 'nine_knots', '2027-01-19',
     'From the inner quay at Skellhaven. I did not go any closer.',
     [('harbourcat', 'That light has seen worse.')]),
    (3207, 'IMG_20261102_193007.jpg', 'Tarnwick light, thirty seconds', HANDLE, '2026-11-02',
     'Long exposure from the ferry steps at Tarnwick.', [('nine_knots', 'Prize winner, that one.')]),
]
MEMBERS = {
    HANDLE: ('3 June 2018', f'Lighthouses, quays and long exposures on the Ostrel Coast. Prints by post: '
                            f'{PERSONAL_MAIL}'),
    'harbourcat': ('19 August 2020', 'Gulls, mostly.'),
    'nine_knots': ('7 March 2022', 'Weather, from the wrong side of the breakwater.'),
}


def photo_site():
    host = 'lensdrift.example'
    page(host, '/', 'Lensdrift', paragraphs(
        'Photographs, kept exactly as you uploaded them. We never touch the file.') + '\n' + table(
        ('Photo', 'Title', 'By', 'Uploaded'),
        [(f'<a href="/p/{ident}">{ident}</a>', title, f'<a href="/u/{by}">{by}</a>', when)
         for ident, _, title, by, when, _, _ in PHOTOS]) + '\n' + paragraphs(
        'A member\'s page is at /u/ and their name.'), weight=6)
    for name, (joined, about) in MEMBERS.items():
        theirs = [(ident, title, when) for ident, _, title, by, when, _, _ in PHOTOS if by == name]
        page(host, f'/u/{name}', f'{name} - Lensdrift', paragraphs(
            f'Member since {joined}.', f'About: {about}') + '\n<ul>\n' + ''.join(
            f'<li><a href="/p/{ident}">{title}</a>, {when}</li>\n' for ident, title, when in theirs)
            + '</ul>', heading=name, weight=None if name == 'nine_knots' else 4)
    for ident, name, title, by, when, said, comments in PHOTOS:
        page(host, f'/p/{ident}', f'{title} - Lensdrift',
             f'<p>By <a href="/u/{by}">{by}</a>, uploaded {when}.</p>\n'
             f'<p><img src="/originals/{name}" width="720" height="480" alt="{title}"></p>\n'
             f'<p>{said}</p>\n'
             f'<p>Original file: <a href="/originals/{name}">{name}</a> (as uploaded, nothing removed)</p>\n'
             + ''.join(f'<p><b>{who}</b>: {line}</p>\n' for who, line in comments),
             heading=title, weight=4 if ident in (3391, 3340) else None)


def harbour_board():
    host = 'ostrelports.example'
    page(host, '/', 'Ostrel Coast Harbour Board', paragraphs(
        'We keep the lights lit, the channels marked and the list of ports current.') + '''
<ul>
<li><a href="/ports">Ports and lights of the Ostrel Coast</a></li>
<li><a href="/data/ports.csv">The same list as a file</a></li>
<li><a href="/data/tides-tarnwick-2027-03.csv">Tide times at Tarnwick, March 2027</a></li>
<li><a href="/notices/ntm-2027-04.pdf">Notice to mariners 04/2027</a></li>
</ul>''', weight=6)
    page(host, '/ports', 'Ports and lights of the Ostrel Coast - Ostrel Coast Harbour Board', paragraphs(
        'The position given is that of each port\'s light, in decimal degrees. South and west are '
        'negative. A light is described as it looks from seaward in daylight.') + '\n' + table(
        ('Port', 'Latitude', 'Longitude', 'Light'),
        [(name, f'{lat:.4f}', f'{lon:.4f}', light) for name, lat, lon, light in PORTS]) + '\n' + paragraphs(
        'The same list as a file: <a href="/data/ports.csv">/data/ports.csv</a>'),
        weight=6, heading='Ports and lights of the Ostrel Coast')
    put(host, '/data/ports.csv', 'port,latitude,longitude,light\n' + ''.join(
        f'{name},{lat:.4f},{lon:.4f},"{light}"\n' for name, lat, lon, light in PORTS))
    index(host, '/data/ports.csv', 'ports.csv', 'port latitude longitude light. ' + ' '.join(
        name for name, _, _, _ in PORTS), 2)
    tides = Noise(303)
    put(host, '/data/tides-tarnwick-2027-03.csv', 'date,high_1,high_2,low_1,low_2\n' + ''.join(
        f'2027-03-{day:02d},{3 + (day * 49 // 60) % 9:02d}{(day * 49 + tides.next(6)) % 60:02d},'
        f'{15 + (day * 49 // 60) % 9:02d}{(day * 49 + 25 + tides.next(6)) % 60:02d},'
        f'{9 + (day * 49 // 60) % 9:02d}{(day * 49 + 12) % 60:02d},{21 + (day * 49 // 60) % 3:02d}{(day * 49 + 37) % 60:02d}\n'
        for day in range(1, 32)))
    index(host, '/data/tides-tarnwick-2027-03.csv', 'tides-tarnwick-2027-03.csv',
          'date high_1 high_2 low_1 low_2. Tide times at Tarnwick, March 2027.', 2)
    put(host, '/notices/ntm-2027-04.pdf', pdf(
        'Notice to mariners 04/2027', 'Ostrel Coast Harbour Board', 'Harbour board notices',
        ['OSTREL COAST HARBOUR BOARD', 'Notice to mariners 04/2027', '', 'Brackmouth quay, north face.',
         'Repairs after the December storm continue until 30 April 2027.', 'Berth on the south face. Keep clear of the works barge.']))
    index(host, '/notices/ntm-2027-04.pdf', 'Notice to mariners 04/2027',
          'Notice to mariners 04/2027. Brackmouth quay, north face. Repairs after the December storm '
          'continue until 30 April 2027.', 3)


NEWS = [
    ('/news/2027/02/a-seventh-port', 'Ferry firm will not say where its seventh port is', '24 February 2027', 6, [
        'Tarnwick Ferries has built a berth and will not say where. The company announced a seventh '
        'port on Tuesday and declined, three times, to name it.',
        'Guesses on the quay run the length of the coast, from Carrowby to Ostrey. A spokeswoman '
        'said the launch on 18 March would settle it.',
        'The harbour board, which licenses every berth on the coast, said it had nothing to add.']),
    ('/news/2027/02/light-list', 'Harbour board publishes this year\'s list of lights', '2 February 2027', 5, [
        'The Ostrel Coast Harbour Board has published its list of ports and lights for 2027, with '
        'the position of every light on the coast and how each is painted.',
        'The list is on the board\'s site at ostrelports.example/ports and as a file for chart plotters.']),
    ('/news/2027/01/rota-row-settled', 'Rota row at Tarnwick Ferries settled', '15 January 2027', 5, [
        'Crew and management at Tarnwick Ferries have agreed a four-on, three-off rota after a month '
        'of argument over the spring timetable.',
        'The company said the new rota would be sent to crew four weeks before each block, as before.']),
    ('/news/2026/12/storm-closes-brackmouth-quay', 'Storm closes Brackmouth quay for two days', '9 December 2026', 4, [
        'Brackmouth quay was closed on Monday and Tuesday after a northerly swell lifted paving on '
        'the north face. Ferries to Tarnwick ran from the south face from Wednesday.']),
    ('/news/2026/11/lensdrift-prizes', 'Local photographers take three Lensdrift prizes', '20 November 2026', 4, [
        f'Three photographers from the coast have won prizes in this year\'s Lensdrift open. The '
        f'night category went to "{HANDLE}" for a thirty-second exposure of the Tarnwick light.',
        'The wildlife prize went to "harbourcat" and the weather prize to "nine_knots". None of the '
        'three would give the Courier a real name.']),
    ('/news/2026/11/winter-timetable', 'Winter ferry timetable: what changes', '5 November 2026', 4, [
        'The winter timetable on the Tarnwick ferries starts on 16 November. The last boat from '
        'Brackmouth moves to 1810 and Marlby drops to four sailings a week.']),
]


def newspaper():
    host = 'ostrelcourier.example'
    page(host, '/', 'The Ostrel Courier', '<ul>\n' + ''.join(
        f'<li>{when}: <a href="{path}">{title}</a></li>\n' for path, title, when, _, _ in NEWS) + '</ul>',
        weight=7)
    for path, title, when, weight, lines in NEWS:
        page(host, path, f'{title} - The Ostrel Courier', paragraphs(when, *lines), weight=weight, heading=title)


THREADS = [
    (1182, 'Anyone got the Tarnwick spring rota?', 4, [
        ('deckhand_pol', 'Lost my copy. It used to be you could pull the export straight off the '
                         'company website if you knew the address.'),
        ('twostroke', 'You still can, and that is not something to say out loud. Ask Ines for a copy.'),
        ('deckhand_pol', 'Understood.')]),
    (1164, 'Is the old Tarnwick web server still up?', 4, [
        ('nine_knots', 'The address the ferry site had before 2024 still answers. It asks for a '
                       'password now.'),
        (HANDLE, 'It is a test copy. Nothing to see.'),
        ('nine_knots', 'DNS Attic says otherwise about "nothing", but fine.')]),
    (1120, 'Best lens for lighthouse shots', 3, [
        ('harbourcat', 'Looking for something wide that does not flare.'),
        (HANDLE, 'A 24mm prime, stopped down. Everything I put on Lensdrift is shot with one.'),
        ('harbourcat', 'Same name there?'), (HANDLE, 'Same name everywhere.')]),
    (1101, 'For sale: outboard parts', 2, [
        ('twostroke', 'Clearing the shed. Carburettors, two gearbox housings, a box of impellers. '
                      'Collect from Tarnwick.')]),
    (1090, 'Brackmouth tide times wrong on the board', 2, [
        ('nine_knots', 'The quay board at Brackmouth is an hour out again.'),
        ('maren_o', 'Thank you. Fixed this morning.')]),
]
FORUM_MEMBERS = {
    'maren_o': ('2014', 212), 'twostroke': ('2012', 1840), 'ivarrow': ('2019', 57), HANDLE: ('2016', 633),
    'wrencast': ('2021', 91), 'harbourcat': ('2020', 402), 'nine_knots': ('2022', 288), 'deckhand_pol': ('2025', 19),
}


def forum():
    host = 'quayboard.example'
    page(host, '/', 'Quayboard', paragraphs('The coast\'s forum. Be civil, and do not post tide times '
                                            'you have not checked.') + '\n<ul>\n' + ''.join(
        f'<li><a href="/t/{ident}">{title}</a> ({len(posts)} posts)</li>\n' for ident, title, _, posts in THREADS)
        + '</ul>\n' + paragraphs('A member\'s page is at /member/ and their name.'), weight=5)
    for ident, title, weight, posts in THREADS:
        page(host, f'/t/{ident}', f'{title} - Quayboard', ''.join(
            f'<p><b><a href="/member/{who}">{who}</a></b>: {html.escape(said)}</p>\n' for who, said in posts),
            weight=weight, heading=title)
    for name, (since, count) in FORUM_MEMBERS.items():
        page(host, f'/member/{name}', f'{name} - Quayboard', paragraphs(
            f'Member since {since}. {count} posts.'), heading=name)


def job_board():
    host = 'deckhands.example'
    page(host, '/', 'Deckhands: work afloat on the Ostrel Coast', '''<ul>
<li><a href="/jobs/2291">Deckhand, Tarnwick Ferries</a></li>
<li><a href="/jobs/2274">Night engineer, Skellhaven Marine Services</a></li>
</ul>''', weight=3)
    page(host, '/jobs/2291', 'Deckhand, Tarnwick Ferries - Deckhands', paragraphs(
        'Two deckhands for the spring timetable, four-on three-off out of Tarnwick.',
        f'Apply to {CREWING[0]} {CREWING[1]}, {mailbox(CREWING[0], CREWING[1])}. No agencies.'),
        weight=3, heading='Deckhand, Tarnwick Ferries')
    page(host, '/jobs/2274', 'Night engineer, Skellhaven Marine Services - Deckhands', paragraphs(
        'Night engineer for a small yard at Skellhaven. Diesel experience wanted, ticket preferred.',
        'Apply at the yard office.'), weight=2, heading='Night engineer, Skellhaven Marine Services')


# --------------------------------------------------------------------------- the registry

def whois_record(domain, created, updated, expires, registrant, organisation, city, mail, servers,
                 admin_mail=None, tech_mail='hostmaster@brinehost.example'):
    lines = [
        '% Namewharf registry WHOIS. This registry and everything in it is invented.', '',
        f'Domain Name: {domain.upper()}',
        f'Registry Domain ID: NW-{zlib.crc32(domain.encode()) % 9000000 + 1000000}',
        'Registrar: Namewharf Registrar',
        'Registrar URL: http://namewharf.example',
        f'Updated Date: {updated}T09:12:44Z', f'Creation Date: {created}T14:02:10Z',
        f'Registry Expiry Date: {expires}T14:02:10Z',
        'Domain Status: clientTransferProhibited',
        f'Registrant Name: {registrant}', *([f'Registrant Organization: {organisation}'] if organisation else []),
        f'Registrant City: {city}', 'Registrant Country: ZZ',
        f'Registrant Email: {mail}', f'Admin Email: {admin_mail or mail}', f'Tech Email: {tech_mail}',
    ] + [f'Name Server: {server.upper()}' for server in servers] + [
        'DNSSEC: unsigned', '', '% Last update of this record: 2027-03-01T04:00:00Z']
    return '\n'.join(lines) + '\n'


BRINE = ('ns1.brinehost.example', 'ns2.brinehost.example')
REGISTRY = {
    DOMAIN: whois_record(DOMAIN, '2011-04-19', '2026-11-03', '2028-04-19', 'Domain Administrator',
                         'Tarnwick Ferries Ltd', 'Tarnwick', PERSONAL_MAIL, BRINE),
    SECOND_DOMAIN: whois_record(SECOND_DOMAIN, '2019-08-30', '2026-08-12', '2027-08-30', 'Private Person',
                                '', 'Tarnwick', PERSONAL_MAIL, ('ns.' + SECOND_DOMAIN,), tech_mail=PERSONAL_MAIL),
    'lensdrift.example': whois_record('lensdrift.example', '2018-01-22', '2026-12-30', '2028-01-22',
                                      'Hostmaster', 'Lensdrift Cooperative', 'Midhaven',
                                      'hostmaster@lensdrift.example', BRINE),
    'lensdrift-cdn.example': whois_record('lensdrift-cdn.example', '2022-08-11', '2026-07-19', '2027-08-11',
                                          'Hostmaster', 'Lensdrift Cooperative', 'Midhaven',
                                          'hostmaster@lensdrift.example', BRINE),
}
for _domain, _organisation, _city, _year in (
        ('trawl.example', 'Trawl Search', 'Norrick', 2009), ('certwake.example', 'Certwake Project', 'Norrick', 2016),
        ('dnsattic.example', 'DNS Attic', 'Orlet', 2013), ('pastedock.example', 'Pastedock', 'Orlet', 2015),
        ('ostrelports.example', 'Ostrel Coast Harbour Board', 'Tarnwick', 2004),
        ('ostrelcourier.example', 'Ostrel Courier Newspapers', 'Tarnwick', 2006),
        ('quayboard.example', 'Quayboard Forum', 'Brackmouth', 2011),
        ('deckhands.example', 'Deckhands Jobs', 'Skellhaven', 2017),
        ('mailquay.example', 'Mailquay Hosted Mail', 'Norrick', 2010),
        ('brinehost.example', 'Brinehost', 'Norrick', 2008), ('postbuoy.example', 'Postbuoy Free Mail', 'Orlet', 2007),
        ('namewharf.example', 'Namewharf Registrar', 'Orlet', 2003)):
    REGISTRY[_domain] = whois_record(_domain, f'{_year}-02-14', '2026-10-01', '2028-02-14', 'Hostmaster',
                                     _organisation, _city, f'hostmaster@{_domain}', BRINE)
NETWORKS = {
    '192.0.2.0/24': ('EXAMPLE-PUBLIC', 'Brinehost shared hosting', 'Norrick'),
    '198.51.100.0/24': ('BRINEHOST-COLO', 'Brinehost colocation, customer-owned machines', 'Tarnwick'),
    '203.0.113.0/24': ('BRINEHOST-CLOUD', 'Brinehost cloud', 'Norrick'),
}
# What the registry said before: the only domain whose record has changed hands.
WHOIS_PAST = {
    DOMAIN: [('2011-04-19', '2019-09-02', 'Maren Oskarby', mailbox('Maren', 'Oskarby')),
             ('2019-09-02', 'present', 'Domain Administrator', PERSONAL_MAIL)],
    SECOND_DOMAIN: [('2019-08-30', 'present', 'Private Person', PERSONAL_MAIL)],
    'lensdrift.example': [('2018-01-22', 'present', 'Hostmaster', 'hostmaster@lensdrift.example')],
    'lensdrift-cdn.example': [('2022-08-11', 'present', 'Hostmaster', 'hostmaster@lensdrift.example')],
}

# --------------------------------------------------------------------------- the name server


def zone(name, servers, extra=(), transfers=False, serial=2027022301, mail=None):
    """One zone as records of [owner, ttl, type, value]. The apex address comes from ADDRESS."""
    records = [[name, 3600, 'SOA', [servers[0], f'hostmaster.{name}', serial, 7200, 3600, 1209600, 3600]]]
    records += [[name, 3600, 'NS', server] for server in servers]
    if name in ADDRESS:
        records.append([name, 300, 'A', ADDRESS[name]])
    if mail:
        records += [[name, 3600, 'MX', [10 * (number + 1), host]] for number, host in enumerate(mail)]
    records += [list(record) for record in extra]
    return {'transfers': transfers, 'records': records}


def host(name, ttl=300):
    return [name, ttl, 'A', ADDRESS[name]]


MAILQUAY = ('mx1.mailquay.example', 'mx2.mailquay.example')
ZONES = {
    'example': zone('example', ('a.nic.example', 'b.nic.example'), serial=2027030401, extra=[
        ['a.nic.example', 3600, 'A', '192.0.2.1'], ['b.nic.example', 3600, 'A', '192.0.2.2']]),
    DOMAIN: zone(DOMAIN, BRINE + (EXTRA_NS,), mail=MAILQUAY, extra=[
        [DOMAIN, 3600, 'TXT', f'v=spf1 ip4:{NEW_ADDRESS} include:_spf.mailquay.example -all'],
        [DOMAIN, 3600, 'TXT', 'trawl-site-verification=7f3a9c1e5b2d'],
        ['_dmarc.' + DOMAIN, 3600, 'TXT', f'v=DMARC1; p=none; rua=mailto:postmaster@{DOMAIN}'],
        ['www.' + DOMAIN, 300, 'CNAME', DOMAIN],
        host('booking.' + DOMAIN), host(HIDDEN_HOST), host(OLD_HOST), host(EXTRA_NS, 3600)]),
    SECOND_DOMAIN: zone(SECOND_DOMAIN, ('ns.' + SECOND_DOMAIN,), transfers=True, serial=2027030102, extra=[
        [SECOND_DOMAIN, 3600, 'TXT', 'v=spf1 -all'],
        host('ns.' + SECOND_DOMAIN, 3600), host('www.' + SECOND_DOMAIN), host(MIRROR_HOST),
        [MIRROR_HOST, 3600, 'TXT', 'tarnwick ops share, copied 0210 nightly']]),
    'lensdrift.example': zone('lensdrift.example', BRINE, mail=MAILQUAY, extra=[
        ['lensdrift.example', 3600, 'TXT', 'v=spf1 include:_spf.mailquay.example -all'],
        ['www.lensdrift.example', 300, 'CNAME', 'lensdrift.example']]),
    'lensdrift-cdn.example': zone('lensdrift-cdn.example', BRINE),
    'mailquay.example': zone('mailquay.example', BRINE, mail=MAILQUAY, extra=[
        host('mx1.mailquay.example'), host('mx2.mailquay.example'),
        ['_spf.mailquay.example', 3600, 'TXT', 'v=spf1 ip4:192.0.2.96/28 -all']]),
    'brinehost.example': zone('brinehost.example', BRINE, extra=[
        host('ns1.brinehost.example', 3600), host('ns2.brinehost.example', 3600)]),
}
for _domain in ('trawl.example', 'certwake.example', 'dnsattic.example', 'pastedock.example',
                'ostrelports.example', 'ostrelcourier.example', 'quayboard.example', 'deckhands.example',
                'postbuoy.example', 'namewharf.example'):
    ZONES[_domain] = zone(_domain, BRINE, extra=[['www.' + _domain, 300, 'CNAME', _domain]],
                          mail=MAILQUAY if _domain == 'postbuoy.example' else None)

# --------------------------------------------------------------------------- the certificate log

ISSUER = 'C=ZZ, O=Ostrel Trust Authority, CN=Ostrel Trust R3'


def certificates():
    """Every certificate the log has seen, oldest first. A renewal is a new entry."""
    issued = []

    def renewals(names, first, every, count):
        year, month, day = (int(part) for part in first.split('-'))
        stamp = year * 372 + (month - 1) * 31 + day - 1
        for _ in range(count):
            y, rest = divmod(stamp, 372)
            m, d = divmod(rest, 31)
            issued.append((f'{y:04d}-{m + 1:02d}-{min(d + 1, 28):02d}', names))
            stamp += every

    renewals([DOMAIN, WWW], '2026-03-09', 62, 6)
    renewals(['booking.' + DOMAIN], '2026-04-02', 93, 4)
    renewals([HIDDEN_HOST], '2026-09-14', 93, 2)
    renewals(['lensdrift.example', 'www.lensdrift.example'], '2026-05-20', 93, 3)
    renewals(['beta.lensdrift.example'], '2023-05-06', 93, 1)
    renewals(['*.' + SECOND_DOMAIN, SECOND_DOMAIN], '2026-08-12', 93, 3)
    for name in ('trawl.example', 'pastedock.example', 'quayboard.example', 'ostrelports.example',
                 'ostrelcourier.example', 'dnsattic.example', 'certwake.example', 'deckhands.example'):
        renewals([name, 'www.' + name], '2026-10-0' + str(1 + len(name) % 8), 93, 2)
    serial, ident, out = Noise(4190), 5120000, []
    # The log numbers entries in the order it took them, so give each its time of day
    # first and number them once they are in order.
    issued = sorted((f'{when}T{serial.next(24):02d}:{serial.next(60):02d}:{serial.next(60):02d}', names)
                    for when, names in sorted(issued))
    for logged, names in issued:
        ident += 37 + serial.next(4000)
        when = logged[:10]
        year, month, day = (int(part) for part in when.split('-'))
        end_month = month + 3
        out.append({'id': ident, 'entry_timestamp': logged, 'not_before': f'{when}T00:00:00',
                    'not_after': f'{year + (end_month > 12):04d}-{(end_month - 1) % 12 + 1:02d}-{day:02d}T23:59:59',
                    'common_name': names[0], 'name_value': '\n'.join(names), 'issuer_name': ISSUER,
                    'serial_number': serial.pick('0123456789abcdef', 32)})
    return out


# --------------------------------------------------------------------------- what the attic remembers

SEEN = [
    # name, type, value, first seen, last seen
    (DOMAIN, 'A', OLD_ADDRESS, '2011-05-02', '2024-06-17'), (DOMAIN, 'A', NEW_ADDRESS, '2024-06-17', 'present'),
    (WWW, 'A', OLD_ADDRESS, '2011-05-02', '2024-06-17'), (WWW, 'A', NEW_ADDRESS, '2024-06-17', 'present'),
    ('booking.' + DOMAIN, 'A', '203.0.113.81', '2024-06-20', 'present'),
    (OLD_HOST, 'A', OLD_ADDRESS, '2024-07-02', 'present'),
    (EXTRA_NS, 'A', HOME_SERVER, '2019-09-04', 'present'),
    ('ns1.' + DOMAIN, 'A', OLD_ADDRESS, '2011-05-02', '2019-09-04'),
    (SECOND_DOMAIN, 'A', HOME_SERVER, '2019-09-01', 'present'),
    ('www.' + SECOND_DOMAIN, 'A', HOME_SERVER, '2019-09-01', 'present'),
    ('ns.' + SECOND_DOMAIN, 'A', HOME_SERVER, '2019-09-01', 'present'),
    ('lensdrift.example', 'A', '192.0.2.51', '2018-02-11', '2022-08-30'),
    ('lensdrift.example', 'A', '192.0.2.50', '2022-08-30', 'present'),
    ('www.lensdrift.example', 'A', '192.0.2.51', '2018-02-11', '2022-08-30'),
    ('www.lensdrift.example', 'A', '192.0.2.50', '2022-08-30', 'present'),
    ('beta.lensdrift.example', 'A', '192.0.2.51', '2023-05-06', '2023-11-02'),
    ('lensdrift-cdn.example', 'A', '192.0.2.52', '2022-08-30', 'present'),
] + [(name, 'A', ADDRESS[name], f'{2009 + len(name) % 9}-03-1{len(name) % 9}', 'present')
     for name in ('trawl.example', 'certwake.example', 'dnsattic.example', 'pastedock.example',
                  'ostrelports.example', 'ostrelcourier.example', 'quayboard.example', 'deckhands.example',
                  'mx1.mailquay.example', 'mx2.mailquay.example', 'ns1.brinehost.example', 'ns2.brinehost.example')]

# --------------------------------------------------------------------------- photographs
# A baseline JPEG writer: integer colour conversion, the integer forward DCT every JPEG
# library ships, the standard tables, 4:2:0. Then Exif by hand, and the scenes themselves.

ZIGZAG = (0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48, 41, 34,
          27, 20, 13, 6, 7, 14, 21, 28, 35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51,
          58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63)
Q_LUMA = (16, 11, 10, 16, 24, 40, 51, 61, 12, 12, 14, 19, 26, 58, 60, 55, 14, 13, 16, 24, 40, 57, 69, 56,
          14, 17, 22, 29, 51, 87, 80, 62, 18, 22, 37, 56, 68, 109, 103, 77, 24, 35, 55, 64, 81, 104, 113, 92,
          49, 64, 78, 87, 103, 121, 120, 101, 72, 92, 95, 98, 112, 100, 103, 99)
Q_CHROMA = (17, 18, 24, 47, 99, 99, 99, 99, 18, 21, 26, 66, 99, 99, 99, 99, 24, 26, 56, 99, 99, 99, 99, 99,
            47, 66, 99, 99, 99, 99, 99, 99) + (99,) * 32
DC_LUMA = ((0, 1, 5, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0), tuple(range(12)))
DC_CHROMA = ((0, 3, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0), tuple(range(12)))
AC_LUMA = ((0, 2, 1, 3, 3, 2, 4, 3, 5, 5, 4, 4, 0, 0, 1, 0x7d), bytes.fromhex(
    '01020300041105122131410613516107227114328191a1082342b1c11552d1f0243362728209'
    '0a161718191a25262728292a3435363738393a434445464748494a535455565758595a636465'
    '666768696a737475767778797a838485868788898a92939495969798999aa2a3a4a5a6a7a8a9'
    'aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae1e2e3e4e5e6e7e8e9ea'
    'f1f2f3f4f5f6f7f8f9fa'))
AC_CHROMA = ((0, 2, 1, 2, 4, 4, 3, 4, 7, 5, 4, 4, 0, 1, 2, 0x77), bytes.fromhex(
    '000102031104052131061241510761711322328108144291a1b1c109233352f0156272d10a16'
    '2434e125f11718191a262728292a35363738393a434445464748494a535455565758595a6364'
    '65666768696a737475767778797a82838485868788898a92939495969798999aa2a3a4a5a6a7'
    'a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae2e3e4e5e6e7e8e9'
    'eaf2f3f4f5f6f7f8f9fa'))
_EVERY_AC = {0x00, 0xf0} | {(run << 4) | size for run in range(16) for size in range(1, 11)}
for _bits, _values in (AC_LUMA, AC_CHROMA):
    assert sum(_bits) == len(_values) == 162 and set(_values) == _EVERY_AC, 'an AC table is mistyped'


def huffman(spec):
    """{symbol: (code, length)} for a table given as (how many codes of each length, symbols)."""
    counts, values = spec
    out, code, at = {}, 0, 0
    for length in range(1, 17):
        for _ in range(counts[length - 1]):
            out[values[at]] = (code, length)
            code, at = code + 1, at + 1
        code <<= 1
    return out


def fdct(block):
    """In: 64 samples with 128 taken off. Out: 64 coefficients, eight times too large."""
    data = list(block)
    for second, (step, span) in enumerate(((1, 8), (8, 1))):
        shift = 15 if second else 11
        half = 1 << (shift - 1)
        for line in range(8):
            base = line * span
            d = [data[base + step * i] for i in range(8)]
            t0, t7, t1, t6 = d[0] + d[7], d[0] - d[7], d[1] + d[6], d[1] - d[6]
            t2, t5, t3, t4 = d[2] + d[5], d[2] - d[5], d[3] + d[4], d[3] - d[4]
            t10, t13, t11, t12 = t0 + t3, t0 - t3, t1 + t2, t1 - t2
            z1 = (t12 + t13) * 4433
            z5 = (t4 + t6 + t5 + t7) * 9633
            za, zb = (t4 + t7) * -7373, (t5 + t6) * -20995
            zc, zd = (t4 + t6) * -16069 + z5, (t5 + t7) * -3196 + z5
            if second:
                data[base], data[base + 4 * step] = (t10 + t11 + 2) >> 2, (t10 - t11 + 2) >> 2
            else:
                data[base], data[base + 4 * step] = (t10 + t11) << 2, (t10 - t11) << 2
            data[base + 2 * step] = (z1 + t13 * 6270 + half) >> shift
            data[base + 6 * step] = (z1 - t12 * 15137 + half) >> shift
            data[base + 7 * step] = (t4 * 2446 + za + zc + half) >> shift
            data[base + 5 * step] = (t5 * 16819 + zb + zd + half) >> shift
            data[base + 3 * step] = (t6 * 25172 + zb + zc + half) >> shift
            data[base + step] = (t7 * 12299 + za + zd + half) >> shift
    return data


class Bits:
    def __init__(self):
        self.out, self.held, self.count = bytearray(), 0, 0

    def put(self, code, length):
        self.held = (self.held << length) | code
        self.count += length
        while self.count >= 8:
            self.count -= 8
            byte = (self.held >> self.count) & 0xff
            self.out.append(byte)
            if byte == 0xff:
                self.out.append(0)                     # an ff in the data is followed by 00
        self.held &= (1 << self.count) - 1

    def flush(self):
        if self.count:
            self.put((1 << (8 - self.count)) - 1, 8 - self.count)


def segment(marker, body):
    return struct.pack('>BBH', 0xff, marker, len(body) + 2) + body


def jpeg(width, height, rgb, quality=84, before=()):
    """A baseline 4:2:0 JPEG of `rgb`, three bytes a pixel. `before` is segments, already
    framed, that go straight after the start-of-image marker: that is where Exif lives."""
    assert width % 16 == 0 and height % 16 == 0 and len(rgb) == width * height * 3
    count = width * height
    luma, blue, red = bytearray(count), [0] * count, [0] * count
    for at in range(count):
        r, g, b = rgb[3 * at], rgb[3 * at + 1], rgb[3 * at + 2]
        luma[at] = (19595 * r + 38470 * g + 7471 * b + 32768) >> 16
        blue[at] = ((-11059 * r - 21709 * g + 32768 * b + 32768) >> 16) + 128
        red[at] = ((32768 * r - 27439 * g - 5329 * b + 32768) >> 16) + 128
    half_w, half_h = width // 2, height // 2

    def halved(plane):
        small = bytearray(half_w * half_h)
        for y in range(half_h):
            top, under = 2 * y * width, (2 * y + 1) * width
            for x in range(half_w):
                total = plane[top + 2 * x] + plane[top + 2 * x + 1] + plane[under + 2 * x] + plane[under + 2 * x + 1]
                small[y * half_w + x] = min(255, max(0, (total + 2) >> 2))
        return small

    blue, red = halved(blue), halved(red)
    scale = 5000 // quality if quality < 50 else 200 - 2 * quality
    tables = [tuple(min(255, max(1, (value * scale + 50) // 100)) for value in base) for base in (Q_LUMA, Q_CHROMA)]
    dc, ac = (huffman(DC_LUMA), huffman(DC_CHROMA)), (huffman(AC_LUMA), huffman(AC_CHROMA))
    bits, last_dc = Bits(), [0, 0, 0]

    def encode(plane, stride, x0, y0, which, component):
        raw = fdct([plane[(y0 + y) * stride + x0 + x] - 128 for y in range(8) for x in range(8)])
        table = tables[which]
        found = []
        for position in ZIGZAG:
            value, divisor = raw[position], table[position] << 3
            found.append((value + (divisor >> 1)) // divisor if value >= 0 else -((-value + (divisor >> 1)) // divisor))
        difference, last_dc[component] = found[0] - last_dc[component], found[0]
        size = abs(difference).bit_length()
        bits.put(*dc[which][size])
        if size:
            bits.put(difference if difference > 0 else difference + (1 << size) - 1, size)
        run, last = 0, max((i for i in range(1, 64) if found[i]), default=0)
        for at in range(1, last + 1):
            value = found[at]
            if not value:
                run += 1
                continue
            while run > 15:
                bits.put(*ac[which][0xf0])
                run -= 16
            size = abs(value).bit_length()
            bits.put(*ac[which][(run << 4) | size])
            bits.put(value if value > 0 else value + (1 << size) - 1, size)
            run = 0
        if last < 63:
            bits.put(*ac[which][0x00])

    for my in range(0, height, 16):
        for mx in range(0, width, 16):
            for dy in (0, 8):
                for dx in (0, 8):
                    encode(luma, width, mx + dx, my + dy, 0, 0)
            encode(blue, half_w, mx // 2, my // 2, 1, 1)
            encode(red, half_w, mx // 2, my // 2, 1, 2)
    bits.flush()
    return (b'\xff\xd8' + b''.join(before)
            + b''.join(segment(0xdb, bytes([number]) + bytes(table[position] for position in ZIGZAG))
                       for number, table in enumerate(tables))
            + segment(0xc0, struct.pack('>BHHB', 8, height, width, 3) + bytes((1, 0x22, 0, 2, 0x11, 1, 3, 0x11, 1)))
            + b''.join(segment(0xc4, bytes([(kind << 4) | number]) + bytes(spec[0]) + bytes(spec[1]))
                       for kind, number, spec in ((0, 0, DC_LUMA), (1, 0, AC_LUMA), (0, 1, DC_CHROMA), (1, 1, AC_CHROMA)))
            + segment(0xda, bytes((3, 1, 0x00, 2, 0x11, 3, 0x11, 0, 63, 0))) + bytes(bits.out) + b'\xff\xd9')


BYTE, ASCII, SHORT, LONG, RATIONAL, UNDEFINED = 1, 2, 3, 4, 5, 7


def text(value):
    return ASCII, len(value) + 1, value.encode('ascii') + b'\0'


def short(*values):
    return SHORT, len(values), struct.pack('<%dH' % len(values), *values)


def long(*values):
    return LONG, len(values), struct.pack('<%dL' % len(values), *values)


def rational(*pairs):
    return RATIONAL, len(pairs), b''.join(struct.pack('<LL', top, bottom) for top, bottom in pairs)


def raw(value, kind=UNDEFINED):
    return kind, len(value), bytes(value)


def directory(entries, start):
    """One TIFF directory at offset `start`, with the values too long to sit in it after it."""
    entries = sorted(entries.items())
    head = 2 + 12 * len(entries) + 4
    listing, heap = struct.pack('<H', len(entries)), b''
    for tag, (kind, count, data) in entries:
        if len(data) <= 4:
            listing += struct.pack('<HHL', tag, kind, count) + data.ljust(4, b'\0')
        else:
            listing += struct.pack('<HHLL', tag, kind, count, start + head + len(heap))
            heap += data + (b'\0' if len(data) % 2 else b'')
    return listing + b'\0\0\0\0' + heap, start + head + len(heap)


def exif(main, detail, gps=None):
    """The body of a JPEG's APP1 segment: 'Exif', then a TIFF holding up to three directories."""
    main = dict(main)
    main[0x8769] = long(0)
    if gps:
        main[0x8825] = long(0)
    _, after_main = directory(main, 8)
    detail_bytes, after_detail = directory(detail, after_main)
    main[0x8769] = long(after_main)
    gps_bytes = b''
    if gps:
        main[0x8825] = long(after_detail)
        gps_bytes, _ = directory(gps, after_detail)
    return b'Exif\0\0II*\0' + struct.pack('<L', 8) + directory(main, 8)[0] + detail_bytes + gps_bytes


def dms(decimal):
    """41.3718 as a camera writes it: 41 degrees, 22 minutes, 18.48 seconds, each a fraction."""
    hundredths = round(abs(decimal) * 360000)
    return (hundredths // 360000, 1), (hundredths // 6000 % 60, 1), (hundredths % 6000, 100)


def camera(make, model, software, taken, offset, exposure, f_stop, iso, focal, lens=None, owner=None,
           serial=None, position=None, altitude=None, utc=None):
    """Exif the way a camera of that make would have written it, as a framed APP1 segment."""
    main = {0x010f: text(make), 0x0110: text(model), 0x0112: short(1), 0x011a: rational((72, 1)),
            0x011b: rational((72, 1)), 0x0128: short(2), 0x0131: text(software), 0x0132: text(taken),
            0x0213: short(1)}
    detail = {0x829a: rational(exposure), 0x829d: rational((f_stop, 10)), 0x8822: short(2), 0x8827: short(iso),
              0x9000: raw(b'0232'), 0x9003: text(taken), 0x9004: text(taken), 0x9010: text(offset),
              0x9011: text(offset), 0x9012: text(offset), 0x9101: raw(b'\x01\x02\x03\x00'), 0x9209: short(16),
              0x920a: rational((focal, 10)), 0xa000: raw(b'0100'), 0xa001: short(1), 0xa002: long(WIDTH),
              0xa003: long(HEIGHT)}
    if owner:
        detail[0xa430] = text(owner)
    if serial:
        detail[0xa431] = text(serial)
    if lens:
        detail[0xa434] = text(lens)
    gps = None
    if position:
        (lat, lon), (date, clock) = position, utc
        gps = {0x0000: raw(bytes((2, 3, 0, 0)), BYTE), 0x0001: text('S' if lat < 0 else 'N'),
               0x0002: rational(*dms(lat)), 0x0003: text('W' if lon < 0 else 'E'), 0x0004: rational(*dms(lon)),
               0x0005: raw(b'\0', BYTE), 0x0006: rational((altitude, 10)),
               0x0007: rational(*((int(part), 1) for part in clock.split(':'))),
               0x0012: text('WGS-84'), 0x001d: text(date)}
    return segment(0xe1, exif(main, detail, gps))


WIDTH, HEIGHT, HORIZON = 720, 480, 262
LOOKS = {
    # sky at the top, sky at the horizon, sea at the horizon, sea in front, land, stone, quay
    'dawn': ((36, 50, 98), (246, 178, 122), (206, 150, 120), (30, 50, 84), (46, 48, 72), (58, 56, 66), (112, 108, 106)),
    'day': ((70, 130, 206), (186, 214, 236), (96, 150, 186), (24, 74, 116), (60, 84, 70), (92, 90, 88), (150, 148, 142)),
    'storm': ((58, 62, 70), (128, 134, 138), (98, 108, 112), (38, 50, 58), (44, 48, 52), (62, 62, 64), (104, 104, 104)),
    'dusk': ((12, 16, 44), (70, 60, 110), (50, 46, 90), (8, 14, 36), (14, 14, 30), (26, 26, 40), (54, 54, 64)),
}
PAINT = {'white': (236, 232, 224), 'red': (188, 44, 40), 'black': (30, 30, 34)}


class Canvas:
    def __init__(self):
        self.rows = [bytearray(WIDTH * 3) for _ in range(HEIGHT)]

    def span(self, y, x0, x1, colour):
        if 0 <= y < HEIGHT:
            x0, x1 = max(0, int(x0)), min(WIDTH, int(x1))
            if x1 > x0:
                self.rows[y][3 * x0:3 * x1] = bytes(colour) * (x1 - x0)

    def gradient(self, y0, y1, top, bottom):
        for y in range(y0, y1):
            k = (y - y0) * 256 // max(1, y1 - y0 - 1)
            self.span(y, 0, WIDTH, tuple((a * (256 - k) + b * k) >> 8 for a, b in zip(top, bottom)))

    def rect(self, x0, y0, x1, y1, colour):
        for y in range(int(y0), int(y1)):
            self.span(y, x0, x1, colour)

    def poly(self, points, colour):
        """Fill a polygon a row at a time."""
        heights = [y for _, y in points]
        for y in range(max(0, min(heights)), min(HEIGHT, max(heights) + 1)):
            cuts = []
            for (xa, ya), (xb, yb) in zip(points, points[1:] + points[:1]):
                if (ya <= y < yb) or (yb <= y < ya):
                    cuts.append(xa + (xb - xa) * (y - ya) // (yb - ya))
            cuts.sort()
            for left, right in zip(cuts[::2], cuts[1::2]):
                self.span(y, left, right + 1, colour)

    def disc(self, cx, cy, radius, colour, above):
        for y in range(cy - radius, min(above, cy + radius + 1)):
            reach = 0
            while (reach + 1) ** 2 + (y - cy) ** 2 <= radius * radius:
                reach += 1
            self.span(y, cx - reach, cx + reach + 1, colour)

    def glow(self, cx, cy, radius, colour, strength, y_to=HEIGHT):
        """Add light round a point: strongest at the centre, gone at the radius."""
        for y in range(max(0, cy - radius), min(y_to, cy + radius)):
            row = self.rows[y]
            for x in range(max(0, cx - radius), min(WIDTH, cx + radius)):
                apart = (x - cx) ** 2 + (y - cy) ** 2
                if apart < radius * radius:
                    k = strength * (radius * radius - apart) // (radius * radius)
                    for c in range(3):
                        row[3 * x + c] = min(255, row[3 * x + c] + (colour[c] * k >> 8))

    def blend(self, x0, y0, x1, y1, colour, alpha):
        for y in range(max(0, y0), min(HEIGHT, y1)):
            row = self.rows[y]
            for x in range(max(0, x0), min(WIDTH, x1)):
                for c in range(3):
                    row[3 * x + c] = (row[3 * x + c] * (256 - alpha) + colour[c] * alpha) >> 8

    def grain(self, noise, amount):
        for row in self.rows:
            for at in range(0, WIDTH * 3, 3):
                change = noise.next(2 * amount + 1) - amount
                for c in range(3):
                    row[at + c] = min(255, max(0, row[at + c] + change))


def lighthouse(canvas, x, foot, tall, tower, band=None, bands=0, lit=False):
    """A tapering tower with a gallery and a lantern, painted the way the harbour board says."""
    top = foot - tall
    canvas.poly([(x - 21, foot), (x + 21, foot), (x + 12, top), (x - 12, top)], PAINT[tower])
    for number in range(bands):
        middle = top + tall * (number + 1) // (bands + 1)
        y0, y1 = middle - tall // 20, middle + tall // 20
        w0, w1 = 12 + 9 * (y0 - top) // tall, 12 + 9 * (y1 - top) // tall
        canvas.poly([(x - w1, y1), (x + w1, y1), (x + w0, y0), (x - w0, y0)], PAINT[band])
    canvas.rect(x - 17, top - 5, x + 18, top, (40, 40, 44))
    canvas.rect(x - 9, top - 24, x + 10, top - 5, (255, 236, 150) if lit else (150, 170, 180))
    for bar in (-9, -3, 3, 9):
        canvas.rect(x + bar, top - 24, x + bar + 1, top - 5, (40, 40, 44))
    canvas.poly([(x - 13, top - 24), (x + 13, top - 24), (x, top - 40)], PAINT['black'])
    if lit:
        canvas.glow(x, top - 15, 46, (255, 230, 150), 150)


def ferry(canvas, x, waterline):
    """A small ferry from the side, bow to the right, in the company's colours."""
    hull, stripe, glass = (232, 232, 228), (22, 96, 110), (36, 52, 70)
    canvas.poly([(x, waterline - 26), (x + 250, waterline - 26), (x + 282, waterline - 40),
                 (x + 262, waterline), (x + 12, waterline)], hull)
    canvas.rect(x + 6, waterline - 8, x + 264, waterline - 3, stripe)
    canvas.rect(x + 40, waterline - 52, x + 206, waterline - 26, hull)
    canvas.rect(x + 150, waterline - 70, x + 200, waterline - 52, hull)
    for window in range(x + 50, x + 200, 14):
        canvas.rect(window, waterline - 44, window + 8, waterline - 36, glass)
    for window in range(x + 156, x + 198, 11):
        canvas.rect(window, waterline - 65, window + 7, waterline - 58, glass)
    canvas.rect(x + 84, waterline - 78, x + 108, waterline - 52, stripe)
    canvas.rect(x + 84, waterline - 84, x + 108, waterline - 78, PAINT['black'])


def harbour(look, seed, light=None, sun=None, boat=None, gulls=0, swell=False):
    """One view from a quay: sky, a headland, the sea, a breakwater and whatever stands on it."""
    sky_top, sky_low, sea_far, sea_near, land, stone, quay = LOOKS[look]
    noise, canvas = Noise(seed), Canvas()
    canvas.gradient(0, HORIZON, sky_top, sky_low)
    if look in ('day', 'storm'):
        cloud = (236, 238, 240) if look == 'day' else (92, 96, 104)
        for _ in range(9):
            cx, cy, wide = noise.next(WIDTH), 30 + noise.next(150), 60 + noise.next(110)
            for puff in range(5):
                canvas.blend(cx + puff * wide // 6 - wide // 2, cy - 8 - noise.next(10),
                             cx + puff * wide // 6 + wide // 3 - wide // 2, cy + 10 + noise.next(8), cloud, 120)
    if sun is not None:
        canvas.glow(sun, HORIZON, 210, (255, 190, 110), 120, y_to=HORIZON)
        canvas.disc(sun, HORIZON + 4, 17, (255, 238, 190), HORIZON)
    canvas.poly([(0, HORIZON), (0, 214), (70, 206), (150, 222), (236, 244), (318, HORIZON)], land)
    canvas.gradient(HORIZON, 404, sea_far, sea_near)
    bright = tuple(min(255, c + 46) for c in sea_far)
    for _ in range(900 if swell else 520):
        y = HORIZON + 2 + noise.next(138)
        x, wide = noise.next(WIDTH), 4 + noise.next(10 + (y - HORIZON) // 5)
        canvas.blend(x, y, x + wide, y + 1 + (1 if swell and noise.next(3) == 0 else 0), bright, 70 + noise.next(60))
    if sun is not None:
        for _ in range(240):
            y = HORIZON + 2 + noise.next(138)
            reach = 6 + (y - HORIZON) // 3
            x = sun - reach + noise.next(2 * reach)
            canvas.blend(x, y, x + 3 + noise.next(9), y + 1, (255, 226, 170), 150)
    if swell:
        for crest in range(7):
            y = HORIZON + 26 + crest * 17 + noise.next(8)
            for _ in range(46):
                x = noise.next(WIDTH)
                canvas.blend(x, y + noise.next(4), x + 8 + noise.next(26), y + 2 + noise.next(4), (226, 232, 232), 150)
    canvas.poly([(404, 318), (WIDTH, 318), (WIDTH, 296), (436, 300)], stone)
    for _ in range(70):
        x, shade = 430 + noise.next(280), noise.next(30) - 14
        canvas.rect(x, 300 + noise.next(14), x + 5 + noise.next(9), 304 + noise.next(13),
                    tuple(max(0, c + shade) for c in stone))
    if light:
        lighthouse(canvas, 596, 300, 138, **light)
    if boat is not None:
        ferry(canvas, boat, 372)
    for _ in range(gulls):
        x, y, wing = 60 + noise.next(600), 40 + noise.next(180), 5 + noise.next(6)
        for step in range(wing):
            canvas.rect(x - step, y - step // 2, x - step + 2, y - step // 2 + 2, PAINT['black'])
            canvas.rect(x + step, y - step // 2, x + step + 2, y - step // 2 + 2, PAINT['black'])
    canvas.poly([(0, 404), (WIDTH, 396), (WIDTH, HEIGHT), (0, HEIGHT)], quay)
    canvas.poly([(0, 404), (WIDTH, 396), (WIDTH, 401), (0, 409)], tuple(max(0, c - 44) for c in quay))
    canvas.poly([(0, 430), (WIDTH, 420), (WIDTH, 426), (0, 437)], (96, 84, 40) if look == 'dusk' else (196, 164, 48))
    for x in (118, 372, 640):
        canvas.rect(x, 384 - x // 90, x + 22, 410 - x // 90, (26, 26, 30))
        canvas.rect(x - 5, 380 - x // 90, x + 27, 388 - x // 90, (26, 26, 30))
    for _ in range(260):
        x, y = noise.next(WIDTH), 440 + noise.next(40)
        canvas.blend(x, y, x + 3 + noise.next(30), y + 1, tuple(max(0, c - 30) for c in quay), 90)
    canvas.grain(noise, 7 if look == 'dusk' else 5)
    return b''.join(bytes(row) for row in canvas.rows)


def painted(port):
    """How lighthouse() should paint a port's light, read from the harbour board's own words."""
    words = next(light for name, _, _, light in PORTS if name == port).lower()
    tower = words.split(' tower')[0]
    found = re.search(r'(one|two|three) (\w+) bands?', words)
    return {'tower': tower, 'band': found.group(2) if found else None,
            'bands': ('one', 'two', 'three').index(found.group(1)) + 1 if found else 0}


def photographs():
    """The four pictures on the photo site, and the copy of one that the press office cleaned."""
    host = 'lensdrift.example'
    serial, owner = 'HM5-0419-22871', f'{ADMIN[0][0]} {ADMIN[1]}'
    berth_exif = camera(CAMERA_MAKE, CAMERA_MODEL, 'H5 firmware 2.1.4', '2027:02:20 06:52:14', '-01:00', (1, 60),
                        56, 400, 240, lens='Halcyard 24mm f/2.8', owner=owner, serial=serial,
                        position=SHOT_FROM, altitude=42, utc=('2027:02:20', '07:52:14'))
    berth = jpeg(WIDTH, HEIGHT, harbour('dawn', 3391, sun=356, boat=40, light=dict(painted(NEW_PORT), lit=True)),
                 before=(berth_exif,))
    put(host, '/originals/IMG_20270220_065214.jpg', berth)
    # What the press office published: the same picture with the one segment taken out,
    # which is byte for byte what `exiftool -all=` leaves.
    cleaned = berth.replace(berth_exif, b'')
    assert len(cleaned) == len(berth) - len(berth_exif) and b'Exif' not in cleaned
    put(WWW, '/press/img/new-berth.jpg', cleaned)
    evening_exif = camera(CAMERA_MAKE, CAMERA_MODEL, 'H5 firmware 2.0.9', '2026:11:02 19:30:07', '-01:00', (30, 1),
                          110, 100, 240, lens='Halcyard 24mm f/2.8', owner=owner, serial=serial,
                          position=(-41.3071, -19.4112), altitude=61, utc=('2026:11:02', '20:30:07'))
    evening = jpeg(WIDTH, HEIGHT, harbour('dusk', 3207, light=dict(painted('Tarnwick'), lit=True)),
                   before=(evening_exif,))
    put(host, '/originals/IMG_20261102_193007.jpg', evening)
    put(WWW, '/press/img/tarnwick-light.jpg', evening.replace(evening_exif, b''))
    put(host, '/originals/DSC_0412.jpg', jpeg(
        WIDTH, HEIGHT, harbour('day', 3355, gulls=14), before=(camera(
            'Orlick', 'S20 Compact', 'S20 v1.3', '2027:01:16 11:04:51', '-01:00', (1, 500), 80, 100, 85),)))
    put(host, '/originals/P3_storm_0119.jpg', jpeg(
        WIDTH, HEIGHT, harbour('storm', 3340, swell=True, light=painted('Skellhaven')), before=(camera(
            'Perrin', 'P3 Lite', 'PerrinOS 6.2', '2027:01:19 16:21:40', '-01:00', (1, 250), 18, 64, 43,
            position=(-41.4385, -19.6111), altitude=38, utc=('2027:01:19', '17:21:40')),)))


def pdf(title, author, creator, lines):
    """One page of plain text as a PDF, with the properties a document carries about its maker."""
    def escaped(value):
        return value.replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')
    stream = 'BT /F1 12 Tf 72 760 Td 16 TL ' + ' '.join(f'({escaped(line)}) Tj T*' for line in lines) + ' ET'
    objects = [
        '<< /Type /Catalog /Pages 2 0 R >>', '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 5 0 R '
        '/Resources << /Font << /F1 4 0 R >> >> >>',
        '<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>',
        f'<< /Length {len(stream)} >>\nstream\n{stream}\nendstream',
        f'<< /Title ({escaped(title)}) /Author ({escaped(author)}) /Creator ({escaped(creator)}) '
        '/Producer (PaperQuay 2.4) /CreationDate (D:20270222101500Z) >>',
    ]
    out, offsets = '%PDF-1.4\n', []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f'{number} 0 obj\n{body}\nendobj\n'
    table_at = len(out)
    out += (f'xref\n0 {len(objects) + 1}\n0000000000 65535 f \n' + ''.join(f'{at:010d} 00000 n \n' for at in offsets)
            + f'trailer\n<< /Size {len(objects) + 1} /Root 1 0 R /Info {len(objects)} 0 R >>\n')
    return (out + f'startxref\n{table_at}\n%%EOF\n').encode('ascii')


# --------------------------------------------------------------------------- writing it out

def file_for(path):
    """The file a URL path is kept in: /staff is staff.html, / is index.html, a.csv is a.csv."""
    if path.endswith('/'):
        return path[1:] + 'index.html'
    leaf = path.rsplit('/', 1)[-1]
    return path[1:] if '.' in leaf else path[1:] + '.html'


def readme():
    listing = '\n'.join(f'  {name:<26}{what}' for name, what in PUBLIC)
    return f'''LETTER OF AUTHORITY - C3T OSINT LAB

To the cadet holding this letter:

You are asked to find out what {COMPANY} gives away to anybody who looks, using
open sources only, and to hand in what you find with c3t submit.

SCOPE
  In scope      Your own box, at the address c3t start printed, on 43/tcp, 53/udp, 53/tcp
                and 80/tcp. Every site named below lives on it and nowhere else.
  Out of scope  Everything else. The real internet has never heard of any name in this
                lab, and nothing tonight needs it.

{COMPANY} does not exist. Neither do its staff, its domains, the sites that
mention it or the addresses they resolve to. They were invented so that you can do to
them what you may never do to a real person or a real organisation without a letter like
this one, signed by somebody entitled to sign it.

THE INTERNET YOU HAVE TONIGHT
Your box answers for every one of these. Ask it for a site by name:

    curl -H 'Host: trawl.example' http://BOX/

{listing}

Also on your box: a WHOIS server on port 43 and a DNS server on port 53.

    whois -h BOX lensdrift.example
    dig @BOX lensdrift.example NS

WHAT TO KEEP
Write down where each fact came from as you find it: the page, the record, the command.
A finding nobody can check is a rumour.

The guide is c3t lab. The tasks are c3t tasks.
'''


def write():
    company_site(), home_server(), paste_site(), photo_site(), harbour_board(), newspaper(), forum(), job_board()
    photographs()
    for folder in (SITES, DATA):
        if folder.exists():
            shutil.rmtree(folder)
        folder.mkdir(parents=True)
    FILES.mkdir(exist_ok=True)
    for (site, path), body in sorted(PAGES.items()):
        target = SITES / site / file_for(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)

    def data(name, value):
        (DATA / name).write_text(json.dumps(value, indent=1, sort_keys=True) + '\n', encoding='ascii')

    by_address, by_mail = {}, {}
    for name, kind, value, first, last in SEEN:
        by_address.setdefault(value, []).append([name, first, last])
    for domain, past in WHOIS_PAST.items():
        for first, last, _, mail in past:
            by_mail.setdefault(mail, []).append([domain, first, last])
    data('site.json', {
        'aliases': {DOMAIN: WWW, 'www.' + SECOND_DOMAIN: SECOND_DOMAIN, 'www.lensdrift.example': 'lensdrift.example',
                    **{'www.' + name: name for name in ('trawl.example', 'certwake.example', 'dnsattic.example',
                                                        'pastedock.example', 'ostrelports.example',
                                                        'ostrelcourier.example', 'quayboard.example',
                                                        'deckhands.example')}},
        'tools': {'trawl.example': 'search', 'certwake.example': 'certificates', 'dnsattic.example': 'attic'},
        'public': PUBLIC, 'domains': sorted(REGISTRY),
        'forbidden': {WWW: [SHARE_DIR, '/press/drafts/']},
        'login': {OLD_HOST: {'user': DEPLOY_USER, 'password': DEPLOY_PASSWORD, 'realm': 'Tarnwick staging'}},
        'no_such_member': {'quayboard.example': '/member/'}, 'watched': DOMAIN,
        'flags': FLAGS, 'results_shown': RESULTS_SHOWN, 'not_real': NOT_REAL})
    data('corpus.json', sorted(CORPUS, key=lambda entry: entry['url']))
    data('whois.json', {'domains': REGISTRY, 'networks': {
        block: f'% Namewharf registry WHOIS. This registry and everything in it is invented.\n\n'
               f'inetnum: {block}\nnetname: {name}\ndescr: {what}\ncity: {city}\ncountry: ZZ\n'
               f'abuse-mailbox: abuse@brinehost.example\n' for block, (name, what, city) in NETWORKS.items()}})
    data('zones.json', ZONES)
    data('certificates.json', certificates())
    data('attic.json', {
        'names': {name: [[first, last, kind, value] for n, kind, value, first, last in SEEN if n == name]
                  for name in sorted({entry[0] for entry in SEEN})},
        'addresses': by_address, 'mail': by_mail,
        'registrations': {domain: [list(row) for row in past] for domain, past in WHOIS_PAST.items()}})
    (FILES / 'README.txt').write_text(readme(), encoding='ascii')


def nearest(position):
    """The port whose light is closest to a position. On a coast this small, flat is fine."""
    return min(PORTS, key=lambda port: (port[1] - position[0]) ** 2 + ((port[2] - position[1]) * 0.75) ** 2)[0]


def answers():
    return [
        (1, ADMIN_MAIL), (2, PERSONAL_MAIL), (3, EXTRA_NS), (4, f'{CAMERA_MODEL}  (or {CAMERA_MAKE} {CAMERA_MODEL})'),
        (5, HIDDEN_HOST), (6, f'a flag, at {FLAGS["crewroom"]}'), (7, f'a flag, at {FLAGS["rota"]}'), (8, HANDLE),
        (9, nearest(SHOT_FROM)), (10, OLD_HOST),
        (11, f'a flag, at {FLAGS["staging"]}  (login {DEPLOY_USER} / {DEPLOY_PASSWORD})'),
        (12, f'a flag, at {FLAGS["mirror"]}  (on {MIRROR_HOST})'),
    ]


if __name__ == '__main__':
    assert nearest(SHOT_FROM) == NEW_PORT
    assert all(port[0] in dict((p[0], p) for p in PORTS) for port in PORTS) and set(SERVED) <= {p[0] for p in PORTS}
    if sys.argv[1:] == ['--answers']:
        for number, value in answers():
            print(f'{number:>3}  {value}')
        raise SystemExit(0)
    write()
    made = sorted(path for folder in (FILES, SITES, DATA) for path in folder.rglob('*') if path.is_file())
    for path in made:
        print(f'{hashlib.sha256(path.read_bytes()).hexdigest()[:12]}  {path.stat().st_size:>8}  '
              f'{path.relative_to(HERE)}')
    print(f'{len(made)} files, {sum(path.stat().st_size for path in made)} bytes, '
          f'{len(CORPUS)} pages in the search engine')
