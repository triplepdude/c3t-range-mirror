PY  ?= python3
OUT ?= out

.PHONY: all one check test export manuals dates posters labs clean

## Build every practice deck into out/
all:
	$(PY) build.py --out "$(OUT)"

## Build a single date:  make one DATE=2026-10-14
one:
	@test -n "$(DATE)" || { echo "usage: make one DATE=2026-10-14"; exit 1; }
	$(PY) build.py $(DATE) --out "$(OUT)"

## Validate every section plan, every lesson and every lab. Run before opening a pull request.
check:
	@$(PY) sectionplans.py
	@$(PY) lessondata.py
	@$(PY) labtools.py

test:
	$(PY) -m unittest discover -s tests -p 'test_generator*.py'
	$(PY) -m unittest discover -s tests -p 'test_lessontools*.py'
	$(PY) -m unittest discover -s tests -p 'test_labs*.py'

## Every lab night on the calendar, and whether its lab holds to its contract.
labs:
	@$(PY) labtools.py

## Show the practice calendar. Change it with: python3 practices.py move 21SEP 22SEP
dates:
	@$(PY) practices.py list

## Cache the poster frame of every YouTube clip a lesson embeds, into content/posters.
posters:
	PYTHONPATH=/tmp/c3t-libs $(PY) deckgen.py --posters

## Rebuild the four role manuals as Word documents into out/manuals.
manuals:
	PYTHONPATH=/tmp/c3t-libs $(PY) docs/manualgen.py --out "$(OUT)/manuals"

## Produce exact PE authoring drafts and calendar/HTB seed data for the server.
export:
	$(PY) export_lessons.py --out "$(OUT)/range"

clean:
	rm -rf $(OUT)
