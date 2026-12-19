PYTHON ?= python3
.PHONY: test doctor build verify clean

test:
	$(PYTHON) -m unittest discover -s tests -v

doctor:
	$(PYTHON) scripts/bottlepass.py doctor

build:
	$(PYTHON) scripts/bottlepass.py build --force

verify:
	$(PYTHON) scripts/bottlepass.py verify

clean:
	$(PYTHON) scripts/bottlepass.py remove --yes
