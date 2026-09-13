# The three manuals

One per role, written against what the platform actually does rather than what it was
planned to do. They share a layout on purpose: the same document in three registers, so
somebody moving from cadet to Section Leader to XO is not learning a new shape each time.

| Manual | For | Covers |
|---|---|---|
| Cadet Handbook | every cadet | getting on the range, the workspace, the night, how work is counted, HTB and THM, the rules |
| Section Leader Field Manual | the four Section Leaders | the 1715 block, attendance, sign-offs, writing next week's drills with `c3t plan`, targets and flags |
| Executive Officer Manual | the XO | the merge queue, the 1700 check, the week, people, the deck, the timers, the limits |

They are published as private pages; the CIC holds the links and shares them. They are not
wired into the CLI, because a private link printed to a cadet who cannot open it is worse
than no link.

## Keeping them true

Each is built from the platform tree rather than from memory, and the facts in them were
read out of the code. When a command changes, the manual is wrong until somebody fixes it,
and the footer of each page says so in as many words: if the page and the platform
disagree, the platform is right.

The Section Leader manual has a second home: `docs/Section-Leader-Guide.md` is published
into `c3t-lessons` as `AUTHORING.md` by `deploy/gitea/publish-lessons.py`, so a Section
Leader with a clone of that repository has the authoring half without a link.
