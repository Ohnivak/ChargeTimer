#!/bin/sh
cd "$(dirname "$0")" || exit 1
if [ ! -d .venv ]; then
  python3 -m venv .venv || { echo "Install python3 with venv support (Debian: python3-venv)"; exit 1; }
  .venv/bin/pip install -r requirements.txt || exit 1
fi
exec .venv/bin/python -m chargetimer
