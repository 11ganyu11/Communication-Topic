#!/usr/bin/env bash
cd "$(dirname "$0")"
.venv/bin/python -c "from app import create_app; create_app(); print('ok')"
exec .venv/bin/python app.py
