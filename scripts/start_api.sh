#!/bin/sh
# Container entrypoint for the API: create tables, make sure there is data,
# then serve. LLM calls can take minutes, hence the long worker timeout.
set -e

python database/init_db.py

if [ ! -f datatables/Interactions.csv ] || [ ! -f datatables/UserStatus.csv ]; then
    echo "No CSVs in datatables/, generating synthetic demo data..."
    python scripts/generate_data.py --force
fi

exec gunicorn --bind "0.0.0.0:${PORT:-5000}" --workers 2 --timeout 200 ccopt_assistant:app
