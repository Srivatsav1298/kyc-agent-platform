# Contributing

Thanks for looking at this project. It is a portfolio demonstration built with fictional data, and contributions that keep it honest and testable are welcome.

## Ground rules

1. Never present demonstration data as real customer data.
2. Never present the local extractive mode as a language model.
3. Never fabricate evaluation metrics. Every number in the documentation must come from a real run.
4. A human decision must always remain required before a case is approved or rejected.
5. Never commit secrets, credentials or a real environment file.

## Local setup

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000
```

```bash
cd frontend
npm install
npm run dev
```

## Checks before opening a pull request

```bash
cd backend
ruff check app tests
ruff format --check app tests
mypy app
python -m pytest -q
```

```bash
cd frontend
npm run build
```

## Adding a sample case

Add fictional documents under `sample_data`, extend the registry seed if the case needs a registry record, and add a labelled row to `evaluation/dataset.jsonl` so the new behaviour is measured rather than assumed.
