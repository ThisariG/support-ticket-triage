# Shortcuts. Every target is a plain command you can also run by hand (see README).
PY ?= python

.PHONY: bootstrap pii-eval pii-scan setup sample train-local test gate-demo demo demo-failures data pipeline pipeline-fail deploy invoke unsigned cleanup

setup:            ## install runtime + dev dependencies
	$(PY) -m pip install -r requirements-dev.txt

sample:           ## regenerate the synthetic sample tickets
	$(PY) scripts/make_sample_data.py

train-local:      ## split + train on the sample data into build/model
	cd ml/src && $(PY) split.py --input ../../data/sample --output ../../build/data && \
	  $(PY) train.py --train ../../build/data/train --model-dir ../../build/model --model-version local

test:             ## unit tests, including the local release-gate failure test
	$(PY) -m pytest

gate-demo:        ## show a bad model being rejected by the release gate
	$(PY) scripts/local_gate_demo.py

demo: train-local ## full workflow offline: local model + fake foundation model
	$(PY) -m app.triage tests/fixtures/tickets_with_pii.json --classifier local --llm fake:ok --show-redacted

demo-failures: train-local  ## each failure path, offline
	$(PY) -m app.triage tests/fixtures/tickets_with_pii.json --classifier local --llm fake:unsafe
	$(PY) -m app.triage tests/fixtures/tickets_with_pii.json --classifier fake:down --llm fake:timeout

data:             ## download the public dataset to data/raw/
	$(PY) scripts/prepare_data.py

pipeline:         ## upsert + run the SageMaker pipeline (needs .env / AWS credentials)
	$(PY) scripts/run_pipeline.py --wait

pipeline-fail:    ## cloud run with a useless model: should stop at RejectCandidate
	$(PY) scripts/run_pipeline.py --model-type dummy --wait

deploy:           ## deploy newest approved version (normally done by GitHub Actions)
	$(PY) scripts/deploy.py

invoke:
	$(PY) scripts/invoke_endpoint.py tests/fixtures/smoke_ticket.json

unsigned:
	bash scripts/unsigned_request.sh

cleanup:
	$(PY) scripts/cleanup.py

bootstrap:        ## one-time AWS setup: make bootstrap REPO=owner/repo
	bash scripts/bootstrap_aws.sh $(REPO)

pii-eval:         ## score the redactor on tickets with fabricated PII (sample data by default)
	$(PY) scripts/inject_pii.py

pii-scan:         ## scan the downloaded dataset for personal data
	$(PY) scripts/scan_pii.py data/raw/tickets.csv
