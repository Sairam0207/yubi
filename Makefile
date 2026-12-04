IMAGE := voiceguard:1.0.0
OUT   := $(CURDIR)/out

.PHONY: run build test bench local-run local-test clean

## One command: build the image and run the full pipeline end to end (< 3 min)
run: build
	mkdir -p "$(OUT)"
	docker run --rm -v "$(OUT):/app/out" $(IMAGE)
	@echo "Dashboard: out/report.html   Metrics: out/metrics.json"

build:
	docker build -t $(IMAGE) .

## Full test suite (unit, edge case, invariant, property-based) inside the container
test: build
	docker run --rm $(IMAGE) python -m pytest

## Throughput vs worker count
bench: build
	mkdir -p "$(OUT)"
	docker run --rm -v "$(OUT):/app/out" $(IMAGE) python -m voiceguard bench --n 20000

## Without Docker (Python 3.11+): pip install -r requirements.txt -r requirements-dev.txt
local-run:
	PYTHONPATH=src python -m voiceguard run --n 20000

local-test:
	python -m pytest

clean:
	rm -rf out data artifacts .pytest_cache .hypothesis
