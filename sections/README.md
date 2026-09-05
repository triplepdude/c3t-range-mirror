# Section training plans

One file per section per practice date:

    sections/2026-10-14/black.yml

Separate files on purpose — four Section Leaders opening four pull requests in the same week
never touch the same file, so they never conflict.

Start from `TEMPLATE.yml`. Full instructions: [`../docs/Section-Leader-Guide.md`](../docs/Section-Leader-Guide.md).

    make check            # validate every plan - do this before you open the PR
    make one DATE=2026-10-14   # build that date's deck and look at your slide

A plan overrides the default drills in `content/<slug>.py`. A date with no submitted plan
still builds — the slide falls back to the defaults and is marked
`DEFAULT - NOT YET SUBMITTED` so the XO can see at a glance who has not submitted.
