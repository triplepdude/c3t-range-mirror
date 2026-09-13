# The four role manuals

One manual per role. They share a layout so moving between roles is not learning a new shape,
and they differ in accent so three open tabs are tellable apart.

| Role | Document | What it is for |
|---|---|---|
| Cadet | `C3T-Cadet-Handbook.docx` | Getting on the range, the one command, the night, HTB and THM |
| Section Leader | `C3T-Section-Leader-Field-Manual.docx` | Attendance, the 1715 block, writing a plan, grading |
| Executive Officer | `C3T-Executive-Officer-Manual.docx` | The brief, the 1700 check, the two merge queues, staging, backups |
| Cadet in Charge | `C3T-Cadet-In-Charge-Manual.docx` | The platform menu, visitors and the demo account, reading the season |

Alongside them, [`INFRASTRUCTURE-REVIEW.md`](INFRASTRUCTURE-REVIEW.md) is an engineering read
of the platform's state, rendered the same way. It is dated on purpose: every figure in it was
taken off the live host on the day it was written, so it is a snapshot and not a standing
claim. Rewrite it, do not patch it.

## Building them

    make manuals

The text lives in [`manuals.py`](manuals.py) and is rendered by
[`manualgen.py`](manualgen.py). They are deliberately not four `.docx` files in the
repository: a manual that is a binary blob drifts, and nobody can see the difference in a
diff. A pull request that changes what a Section Leader has to do shows up as a change to
the sentence that says so.

Rendering needs `python-docx`:

    pip install --target /tmp/c3t-libs python-docx

## The rule for keeping them true

If you change the platform and not `manuals.py`, you have made the manual wrong. A manual
that describes last month's platform is worse than no manual, because somebody will follow
it at 1750 on a practice night.
