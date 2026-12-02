# The four role manuals

One manual per role. They share a layout so moving between roles is not learning a new shape,
and they differ in accent so three open tabs are tellable apart.

| Role | Document | What it is for |
|---|---|---|
| Cadet | `C3T-Cadet-Handbook.docx` | Getting on the range, a practice night step by step, the commands, the desktop, HTB and THM |
| Section Leader | `C3T-Section-Leader-Field-Manual.docx` | Attendance, the 1715 block, writing a plan, the decks, grading |
| Executive Officer | `C3T-Executive-Officer-Manual.docx` | The brief, the 1700 check, the merge queues, staging, updating the range, backups |
| Cadet in Charge | `C3T-Cadet-In-Charge-Manual.docx` | The platform menu, visitors and the demo account, reading the season |

## Three ways to read one

The text lives once, in [`manuals.py`](manuals.py), and reaches a reader three ways:

| Where | How |
|---|---|
| In a terminal on the range | `c3t howto`, or `c3t howto sl`, `xo`, `cic`, `cadet` for another role's |
| In a browser | `https://172.31.1.2/handbook`. The cadet handbook needs no sign-in; the others take any account |
| On paper | `make manuals` writes the four Word documents into `out/manuals/` |

They are deliberately not four `.docx` files in the repository: a manual that is a binary
blob drifts, and nobody can see the difference in a diff. A pull request that changes what a
Section Leader has to do shows up as a change to the sentence that says so.

Rendering the Word documents needs `python-docx`:

    pip install --target /tmp/c3t-libs python-docx

## The rule for keeping them true

If you change the platform and not `manuals.py`, you have made the manual wrong. A manual
that describes last month's platform is worse than no manual, because somebody will follow
it at 1750 on a practice night.

Two things hold you to it. `tests/test_manuals.py` fails when a manual names a command that
does not exist or leaves out one that does. And the range serves the copy that was built into
its platform image, so an edit reaches `c3t howto` and `/handbook` only when somebody runs
`sudo c3tctl upgrade --from <checkout>`.

## The other documents here

| Document | What it is |
|---|---|
| [`BFE-Server.md`](BFE-Server.md) | The design and the reasoning behind it, reconciled with the code on 1 DEC 2026. Sections headed *September 2026 plan* are kept as written |
| [`Section-Leader-Guide.md`](Section-Leader-Guide.md) | How to write a section plan. Published into `c3t-lessons` as its `AUTHORING.md` |
| [`INFRASTRUCTURE-REVIEW.md`](INFRASTRUCTURE-REVIEW.md) | An engineering read of the platform's state on the day it was written. A snapshot, not a standing claim; findings since closed carry a dated note |
| [`IDEAS.md`](IDEAS.md) | What might be built next. Things leave it by being built or struck out with a reason |
| [`AY27-SPRING-PLAN.md`](AY27-SPRING-PLAN.md) | The spring semester: calendar, team-against-team nights, and what has to exist by January |
