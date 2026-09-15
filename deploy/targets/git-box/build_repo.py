#!/usr/bin/env python3
"""Writes the Armory checkout that section-git-box serves. Runs once, at image build time.

There is no git binary in the base image and the build has no network, so the repository
is written out by hand. That is less of a workaround than it looks: a loose object is zlib
over "<type> <length>\\0<body>", a tree entry is "<mode> <name>\\0<20 raw bytes of sha1>",
a ref is a file holding a hex sha, and the dumb-HTTP listing in info/refs is one
"<sha>\\t<ref>" line. Real git reads exactly that, which is why the result clones.

Three commits. The first two carry ops/maintenance.env; the third removes it from the
tree. The blob stays reachable from the first commit, and it is the only thing on this box
that names the maintenance endpoint or the token it wants.

The dates are fixed so that two builds of this image produce the same object ids, and so a
Section Leader reading `git log` sees the same shas the last section saw.
"""
import calendar
import hashlib
import os
import sys
import time
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from app import DOCROOT, MAINT_HEADER, MAINT_TOKEN

GIT = os.path.join(DOCROOT, '.git')
BRANCH = 'refs/heads/main'

STYLE = """body { font-family: sans-serif; margin: 3em auto; max-width: 40em; }
h1 { border-bottom: 1px solid #999; }
li { margin: 0.3em 0; }
"""

CONFIG = """[core]
\trepositoryformatversion = 0
\tfilemode = true
\tbare = false
\tlogallrefupdates = true
[remote "origin"]
\turl = ssh://git@vcs.drill.local/eng/armory.git
\tfetch = +refs/heads/*:refs/remotes/origin/*
[branch "main"]
\tremote = origin
\tmerge = refs/heads/main
"""

# The payoff. It names the endpoint, the header and the token, because a cadet who has done
# the work of recovering a deleted blob should be reading a credential, not guessing a URL.
MAINT_ENV = """# Sourced by the armory unit on the web host. Do not check this out on a laptop.
# Support pulls a page back without a shell with:
#   curl -H "{header}: $MAINT_TOKEN" 'http://armory/ops/fetch?file=index.html'
MAINT_ENDPOINT=/ops/fetch
MAINT_HEADER={header}
MAINT_TOKEN={token}
""".format(header=MAINT_HEADER, token=MAINT_TOKEN)

DEPLOY_MD = """# Deploying the Armory

There is no build step. The deploy account checks the repository out on the web host and
rsyncs the working copy into the document root exactly as it stands, so whatever is in the
checkout is what the web server hands out. Pushing to main is deploying.

    rsync -a --delete checkout/ /srv/www/armory/

Ask before moving the document root. nginx serves it directly, autoindex off.
"""

TOOLS_MD = """# Tool list

    armory      gtaylor    web host, port 80
    tapecheck   m.ross     backup host, nightly cron
    rollcall    gtaylor    laptops only

Add a row when you add a tool. The index links whatever ends up in this directory.
"""

OPS_MD = """# Operations

The maintenance endpoint stays on the deployed host. It exists so support can pull a page
back out of the document root without asking for a shell on the web host, and it is not
linked from the site.

The token for it is no longer in this repository. It is set in the service environment on
the web host instead. Ask the section chief if you need it.
"""


def index_html(links):
    items = '\n'.join('    <li><a href="{0}">{1}</a></li>'.format(href, text)
                      for href, text in links)
    return """<!doctype html>
<html>
<head><title>Armory</title><link rel="stylesheet" href="/static/style.css"></head>
<body>
  <h1>Armory</h1>
  <p>Internal tool index for the engineering section. Static site, no build step.</p>
  <ul>
{0}
  </ul>
</body>
</html>
""".format(items)


def at(stamp):
    """A fixed author date. The stamp is local time on a -0400 host; git stores UTC."""
    return calendar.timegm(time.strptime(stamp, '%Y-%m-%dT%H:%M:%S')) + 4 * 3600


COMMITS = [
    ('Initial import of the Armory index',
     'G. Taylor <gtaylor@drill.local>', at('2026-08-18T09:14:00'),
     {'index.html': index_html([]),
      'static/style.css': STYLE,
      'ops/maintenance.env': MAINT_ENV}),
    ('Add the deploy and tool notes',
     'G. Taylor <gtaylor@drill.local>', at('2026-08-25T16:02:00'),
     {'index.html': index_html([('/notes/tools.md', 'Tool list'),
                                ('/notes/deploy.md', 'How this site is deployed')]),
      'static/style.css': STYLE,
      'ops/maintenance.env': MAINT_ENV,
      'notes/deploy.md': DEPLOY_MD,
      'notes/tools.md': TOOLS_MD}),
    ('Move the maintenance token out of the tree',
     'M. Ross <m.ross@drill.local>', at('2026-09-02T11:47:00'),
     {'index.html': index_html([('/notes/tools.md', 'Tool list'),
                                ('/notes/deploy.md', 'How this site is deployed'),
                                ('/notes/ops.md', 'Operations notes')]),
      'static/style.css': STYLE,
      'notes/deploy.md': DEPLOY_MD,
      'notes/tools.md': TOOLS_MD,
      'notes/ops.md': OPS_MD}),
]


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as handle:
        handle.write(text)
    os.chmod(path, 0o644)


def store(kind, body):
    """One loose object, returned by id. This is the whole of git's object format."""
    payload = '{0} {1}'.format(kind, len(body)).encode() + b'\0' + body
    oid = hashlib.sha1(payload).hexdigest()
    path = os.path.join(GIT, 'objects', oid[:2], oid[2:])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as handle:
        handle.write(zlib.compress(payload))
    os.chmod(path, 0o444)
    return oid


def nest(snapshot):
    root = {}
    for path, text in snapshot.items():
        node = root
        parts = path.split('/')
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = text
    return root


def write_tree(node):
    """Entries sort by name, and a directory sorts as though its name ended in a slash.

    Git checks that ordering when it reads a tree back. Getting it wrong produces a
    repository that clones and then fails fsck, which is a worse thing to hand a cadet
    than no repository at all.
    """
    records = []
    for name, value in node.items():
        if isinstance(value, dict):
            records.append((b'40000', name, write_tree(value), '/'))
        else:
            records.append((b'100644', name, store('blob', value.encode()), ''))
    records.sort(key=lambda record: record[1] + record[3])
    payload = b''.join(mode + b' ' + name.encode() + b'\0' + bytes.fromhex(oid)
                       for mode, name, oid, _ in records)
    return store('tree', payload)


def write_commit(tree, parent, message, author, when):
    lines = ['tree ' + tree]
    if parent:
        lines.append('parent ' + parent)
    lines.append('author {0} {1} -0400'.format(author, when))
    lines.append('committer {0} {1} -0400'.format(author, when))
    lines.append('')
    lines.append(message)
    return store('commit', ('\n'.join(lines) + '\n').encode())


def main():
    head = ''
    for message, author, when, snapshot in COMMITS:
        head = write_commit(write_tree(nest(snapshot)), head, message, author, when)
    # The document root is the last commit checked out, and only the last commit. The
    # deleted file is present in the object store and absent from the tree, which is the
    # difference the whole drill turns on.
    for path, text in COMMITS[-1][3].items():
        write(os.path.join(DOCROOT, path), text)
    write(os.path.join(GIT, 'HEAD'), 'ref: {0}\n'.format(BRANCH))
    write(os.path.join(GIT, BRANCH), head + '\n')
    # info/refs and objects/info/packs are what `git update-server-info` leaves behind, and
    # without them a clone over plain HTTP has no idea what this repository contains.
    write(os.path.join(GIT, 'info/refs'), '{0}\t{1}\n'.format(head, BRANCH))
    write(os.path.join(GIT, 'objects/info/packs'), '')
    write(os.path.join(GIT, 'config'), CONFIG)
    write(os.path.join(GIT, 'description'), 'Armory - internal tool index\n')
    print('armory checkout at {0}, head {1}'.format(DOCROOT, head))


if __name__ == '__main__':
    main()
