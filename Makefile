.PHONY: setup sample run weekly test clean-data postgres
PY ?= python

setup:
	$(PY) -m venv .venv && .venv/bin/pip install -r requirements.txt

sample:            ## generate 21 days of messy demo CSVs into data/incoming
	$(PY) scripts/generate_sample_data.py --days 21

run:               ## ingest everything in data/incoming + daily report
	$(PY) -m pipeline.run --report daily

weekly:            ## rebuild the weekly report from what is already loaded
	$(PY) -m pipeline.run --skip-ingest --report weekly

test:
	$(PY) -m unittest discover -s tests -t . -v

postgres:          ## start a local PostgreSQL for the DATABASE_URL in .env.example
	docker compose up -d

clean-data:        ## wipe warehouse, archives, reports (keeps code)
	rm -rf data/warehouse.db data/processed data/failed data/rejected data/reports data/exports logs
