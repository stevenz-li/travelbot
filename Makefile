.PHONY: install demo serve scan bot test run docker-up docker-down clean

install:        ## create .venv, install, copy .env
	bash scripts/install.sh

demo:           ## populate the dashboard with synthetic data (no keys needed)
	travelbot scan --demo --quiet

serve:          ## local dashboard on :8787
	travelbot serve

scan:           ## one real scan
	travelbot scan

bot:            ## Telegram approve/skip loop
	travelbot bot

run:            ## dashboard + bot + periodic scanner
	bash scripts/run_local.sh

test:
	python -m pytest -q

docker-up:
	docker compose up -d --build

docker-down:
	docker compose down

clean:
	rm -rf .pytest_cache **/__pycache__ *.egg-info build dist
