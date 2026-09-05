PY  ?= python3
OUT ?= out

.PHONY: all one check clean

## Build every practice deck into out/
all:
	$(PY) build.py

## Build a single date:  make one DATE=2026-10-14
one:
	@test -n "$(DATE)" || { echo "usage: make one DATE=2026-10-14"; exit 1; }
	$(PY) build.py $(DATE)

## Validate every submitted section plan. Run before opening a pull request.
check:
	@$(PY) sectionplans.py

clean:
	rm -rf $(OUT)
