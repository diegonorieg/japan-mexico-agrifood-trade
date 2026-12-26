#!/bin/zsh
# Monthly update: download e-Stat -> clean -> monthly notes (Markdown + charts)
cd "$(dirname "$0")"
source .venv/bin/activate 2>/dev/null
echo "===== $(date) ====="
python3 src/01_extract_estat.py || { echo "Download failed"; exit 1; }
python3 src/02_clean_trade.py   || { echo "Cleaning failed"; exit 1; }
python3 src/03_monthly_note.py  || { echo "Short note failed"; exit 1; }
python3 src/05_monthly_note.py  || { echo "Full note failed"; exit 1; }
echo "Done: data/clean updated and notes in reports/. Next: Power BI > Refresh"
