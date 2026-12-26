#!/bin/zsh
# Ejecuta la extracción incremental de e-Stat (Mac). Uso: ./run_extract.sh
cd "$(dirname "$0")"
source .venv/bin/activate 2>/dev/null
python3 src/01_extract_estat.py "$@"
