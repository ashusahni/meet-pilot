#!/usr/bin/env bash
cd "$(dirname "$0")"
[[ -f venv_win/Scripts/activate ]] && source venv_win/Scripts/activate
# On Unix you might use: source .venv/bin/activate
python -m backend.main
