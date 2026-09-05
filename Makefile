PY  ?= python3
OUT ?= out

.PHONY: all one check test export clean

## Build every practice deck into out/
all:
	$(PY) build.py --out "$(OUT)"

## Build a single date:  make one DATE=2026-10-14
one:
	@test -n "$(DATE)" || { echo "usage: make one DATE=2026-10-14"; exit 1; }
	$(PY) build.py $(DATE) --out "$(OUT)"

## Validate every submitted section plan. Run before opening a pull request.
check:
	@$(PY) sectionplans.py
	@$(PY) lessondata.py

test:
	$(PY) -m unittest discover -s tests -p 'test_generator*.py'

## Produce exact PE authoring drafts and calendar/HTB seed data for the server.
export:
	$(PY) export_lessons.py --out "$(OUT)/range"

clean:
	rm -rf $(OUT)
