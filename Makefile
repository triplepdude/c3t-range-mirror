PY  ?= python3
OUT ?= out

.PHONY: all one clean check

## Build every practice deck into out/
all:
	$(PY) build.py

## Build a single date:  make one DATE=2026-09-21
one:
	@test -n "$(DATE)" || { echo "usage: make one DATE=2026-09-21"; exit 1; }
	$(PY) build.py $(DATE)

## Open every built deck and print its slide count
check:
	@$(PY) -c "import glob; from pptx import Presentation; [print(len(Presentation(f).slides._sldIdLst), f) for f in sorted(glob.glob('$(OUT)/*.pptx'))]"

clean:
	rm -rf $(OUT)
