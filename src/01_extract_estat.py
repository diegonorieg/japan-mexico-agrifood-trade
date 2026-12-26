"""
FASE 1 - EXTRACCIÓN
Proyecto: Comercio agroalimentario Japón–México
Fuente:   e-Stat (政府統計の総合窓口) - 普通貿易統計 (código 00350300),
          tabla 品別国別表 (por producto HS y por país), mensual, CSV.

Qué hace este script
  1. Consulta el catálogo de archivos de e-Stat (API getDataCatalog).
  2. Se queda solo con los CSV de 品別国別表 de exportación (輸出) e importación (輸入).
  3. Descarga los archivos crudos SIN modificarlos a data/raw/estat/<FLUJO>/<AÑO>/.
  4. Lleva un manifiesto (_manifest.csv) para descargar solo lo nuevo o lo actualizado.

Uso (desde la carpeta del proyecto):
  python src/01_extract_estat.py --discover        -> solo lista lo que encontraría (no descarga)
  python src/01_extract_estat.py --year 2025       -> descarga un año (prueba)
  python src/01_extract_estat.py                   -> descarga todo desde start_year (incremental)
  python src/01_extract_estat.py --force           -> vuelve a descargar todo

La limpieza (filtrar México, HS 01-24, convertir unidades) es la FASE 2.
"""

import os
import re
import sys
import json
import time
import argparse
import logging
from datetime import datetime

import numpy as np
import pandas as pd
import requests

# ---------------------------------------------------------------------------
# Rutas del proyecto (todo relativo a la carpeta del proyecto, con os)
# ---------------------------------------------------------------------------
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(BASE_DIR, "config", "settings.json")
RAW_DIR = os.path.join(BASE_DIR, "data", "raw", "estat")
LOG_DIR = os.path.join(BASE_DIR, "logs")
MANIFEST_PATH = os.path.join(RAW_DIR, "_manifest.csv")

API_URL = "https://api.e-stat.go.jp/rest/3.0/app/json/getDataCatalog"
FLOW_CODES = {"輸出": "EXP", "輸入": "IMP"}


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------
def setup_logging():
    os.makedirs(LOG_DIR, exist_ok=True)
    log_file = os.path.join(LOG_DIR, f"extract_{datetime.now():%Y%m%d}.log")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        handlers=[logging.FileHandler(log_file, encoding="utf-8"),
                  logging.StreamHandler(sys.stdout)],
    )
    return log_file


def load_settings():
    with open(CONFIG_PATH, encoding="utf-8") as f:
        cfg = json.load(f)
    # La variable de entorno tiene prioridad (más seguro que dejarla en el archivo)
    cfg["estat_app_id"] = os.environ.get("ESTAT_APP_ID", cfg.get("estat_app_id", ""))
    if not cfg["estat_app_id"] or cfg["estat_app_id"].startswith("PEGA_AQUI"):
        sys.exit("ERROR: falta tu appId de e-Stat. Ponlo en config/settings.json "
                 "o en la variable de entorno ESTAT_APP_ID.")
    cfg["end_year"] = cfg.get("end_year") or datetime.now().year
    return cfg


def as_list(x):
    """La API devuelve un dict cuando hay 1 elemento y una lista cuando hay varios."""
    if x is None:
        return []
    return x if isinstance(x, list) else [x]


def collect_text(obj):
    """Junta todo el texto de un nodo JSON (títulos anidados, '$', etc.)."""
    if isinstance(obj, dict):
        return " ".join(collect_text(v) for v in obj.values())
    if isinstance(obj, list):
        return " ".join(collect_text(v) for v in obj)
    return "" if obj is None else str(obj)


# ---------------------------------------------------------------------------
# 1. Catálogo
# ---------------------------------------------------------------------------
def fetch_catalog(cfg, start_year, end_year):
    """Recorre todas las páginas de getDataCatalog y regresa un DataFrame de recursos."""
    rows, start_pos = [], 1
    while True:
        params = {
            "appId": cfg["estat_app_id"],
            "lang": "J",
            "statsCode": cfg["stats_code"],
            "searchWord": cfg["search_word"],
            "surveyYears": f"{start_year}01-{end_year}12",
            "dataType": "CSV",
            "limit": 100,
            "startPosition": start_pos,
        }
        r = requests.get(API_URL, params=params, timeout=cfg["timeout_seconds"])
        r.raise_for_status()
        root = r.json().get("GET_DATA_CATALOG", {})
        result = root.get("RESULT", {})
        status = int(result.get("STATUS", -1))
        if status == 1:          # consulta correcta, pero sin datos
            break
        if status != 0:
            raise RuntimeError(f"e-Stat respondió STATUS={status}: {result.get('ERROR_MSG')}")

        lst = root.get("DATA_CATALOG_LIST_INF", {})
        for cat in as_list(lst.get("DATA_CATALOG_INF")):
            dataset_text = collect_text(cat.get("DATASET", {}))
            for res in as_list(cat.get("RESOURCES", {}).get("RESOURCE")):
                rows.append({
                    "catalog_id": cat.get("@id"),
                    "resource_id": res.get("@id"),
                    "title": collect_text(res.get("TITLE", {})).strip(),
                    "dataset_text": dataset_text.strip(),
                    "format": str(res.get("FORMAT", "")).upper(),
                    "url": res.get("URL"),
                    "release_date": res.get("RELEASE_DATE"),
                    "last_modified": res.get("LAST_MODIFIED_DATE"),
                    "survey_date": collect_text(res.get("TITLE", {}).get("SURVEY_DATE")
                                                if isinstance(res.get("TITLE"), dict) else None),
                })

        next_key = lst.get("RESULT_INF", {}).get("NEXT_KEY")
        logging.info(f"Catálogo: {len(rows)} recursos leídos (startPosition={start_pos})")
        if not next_key:
            break
        start_pos = int(next_key)
        time.sleep(cfg["request_pause_seconds"])
    return pd.DataFrame(rows)


def parse_year_month(row):
    """Obtiene año y mes del recurso: primero SURVEY_DATE (AAAAMM), luego el título."""
    sd = re.sub(r"\D", "", str(row.get("survey_date") or ""))
    if len(sd) >= 6:
        return int(sd[:4]), int(sd[4:6])
    text = f"{row['title']} {row['dataset_text']}"
    m = re.search(r"(\d{4})年\s*(\d{1,2})月", text)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = re.search(r"(\d{4})年", text)
    return (int(m.group(1)), np.nan) if m else (np.nan, np.nan)


def chapter_overlaps(text, lo, hi):
    """Revisa si los capítulos HS del título (ej. '01-05類', '15類') se cruzan con [lo, hi].
    Si el título no menciona capítulos, se conserva el archivo."""
    m = re.search(r"(\d{1,2})\s*[-～~－]\s*(\d{1,2})\s*類", text)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
    else:
        m = re.search(r"(\d{1,2})\s*類", text)
        if not m:
            return True
        a = b = int(m.group(1))
    return not (b < lo or a > hi)


def filter_catalog(df, cfg):
    """Deja solo los CSV de 品別国別表 (全国分) de exportación/importación."""
    if df.empty:
        return df
    text = df["title"] + " " + df["dataset_text"]
    keep = df["format"].str.contains("CSV", na=False) & text.str.contains(cfg["search_word"], na=False)
    for w in cfg["exclude_words"]:
        keep &= ~text.str.contains(w, na=False)

    df = df[keep].copy()
    df["flow"] = np.select(
        [df["title"].str.contains("輸出") | df["dataset_text"].str.contains("輸出"),
         df["title"].str.contains("輸入") | df["dataset_text"].str.contains("輸入")],
        ["EXP", "IMP"], default="")
    wanted = [FLOW_CODES[f] for f in cfg["flows"]]
    df = df[df["flow"].isin(wanted)]

    ym = df.apply(parse_year_month, axis=1, result_type="expand")
    df["year"], df["month"] = ym[0], ym[1]
    df = df[df["year"].between(cfg["start_year"], cfg["end_year"])]

    lo, hi = cfg["hs_chapters"]
    df = df[(df["title"] + " " + df["dataset_text"]).apply(chapter_overlaps, args=(lo, hi))]
    return df.drop_duplicates("resource_id").sort_values(["flow", "year", "month"])


# ---------------------------------------------------------------------------
# 2. Descarga incremental
# ---------------------------------------------------------------------------
def load_manifest():
    if os.path.exists(MANIFEST_PATH):
        return pd.read_csv(MANIFEST_PATH, dtype=str)
    return pd.DataFrame(columns=["resource_id", "last_modified", "file_path",
                                 "flow", "year", "month", "bytes", "downloaded_at"])


def target_path(row):
    year = int(row["year"])
    month = f"{int(row['month']):02d}" if pd.notna(row["month"]) else "00"
    folder = os.path.join(RAW_DIR, row["flow"], str(year))
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, f"{year}-{month}_{row['resource_id']}.csv")


def download_all(todo, cfg, force=False, max_files=None):
    manifest = load_manifest()
    done = dict(zip(manifest["resource_id"], manifest["last_modified"]))
    new_rows, n = [], 0

    for _, row in todo.iterrows():
        rid, lm = str(row["resource_id"]), str(row["last_modified"])
        path = target_path(row)
        if not force and done.get(rid) == lm and os.path.exists(path):
            continue                      # ya lo tenemos y no cambió
        if max_files and n >= max_files:
            break

        logging.info(f"Descargando {row['flow']} {row['year']:.0f}-{row['month']:02.0f} -> {os.path.basename(path)}")
        try:
            r = requests.get(row["url"], timeout=cfg["timeout_seconds"])
            r.raise_for_status()
            with open(path, "wb") as f:      # bytes crudos: no se toca el archivo original
                f.write(r.content)
            new_rows.append({
                "resource_id": rid, "last_modified": lm,
                "file_path": os.path.relpath(path, BASE_DIR),
                "flow": row["flow"], "year": int(row["year"]),
                "month": "" if pd.isna(row["month"]) else int(row["month"]),
                "bytes": len(r.content), "downloaded_at": datetime.now().isoformat(timespec="seconds"),
            })
            n += 1
        except requests.RequestException as e:
            logging.error(f"Falló {rid}: {e}")
        time.sleep(cfg["request_pause_seconds"])

    if new_rows:
        manifest = manifest[~manifest["resource_id"].isin([r["resource_id"] for r in new_rows])]
        manifest = pd.concat([manifest, pd.DataFrame(new_rows).astype(str)], ignore_index=True)
        manifest.to_csv(MANIFEST_PATH, index=False, encoding="utf-8-sig")
    return n


# ---------------------------------------------------------------------------
# Principal
# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="Extracción e-Stat 品別国別表")
    ap.add_argument("--discover", action="store_true", help="solo consulta el catálogo, no descarga")
    ap.add_argument("--year", type=int, help="limitar a un solo año")
    ap.add_argument("--force", action="store_true", help="volver a descargar aunque ya exista")
    ap.add_argument("--max-files", type=int, help="máximo de archivos a descargar (pruebas)")
    args = ap.parse_args()

    log_file = setup_logging()
    cfg = load_settings()
    if args.year:
        cfg["start_year"] = cfg["end_year"] = args.year
    os.makedirs(RAW_DIR, exist_ok=True)

    logging.info(f"Consultando catálogo e-Stat {cfg['start_year']}–{cfg['end_year']} ...")
    catalog = fetch_catalog(cfg, cfg["start_year"], cfg["end_year"])
    stamp = f"{datetime.now():%Y%m%d}"
    catalog.to_csv(os.path.join(RAW_DIR, f"_catalog_raw_{stamp}.csv"), index=False, encoding="utf-8-sig")

    todo = filter_catalog(catalog, cfg)
    todo.to_csv(os.path.join(RAW_DIR, f"_catalog_filtered_{stamp}.csv"), index=False, encoding="utf-8-sig")
    logging.info(f"Recursos en catálogo: {len(catalog)} | seleccionados: {len(todo)}")
    if not todo.empty:
        logging.info("\n" + todo.groupby(["flow", "year"]).size().unstack(0).fillna(0).astype(int).to_string())

    if args.discover:
        logging.info("Modo --discover: no se descargó nada. Revisa _catalog_filtered_*.csv")
        return
    n = download_all(todo, cfg, force=args.force, max_files=args.max_files)
    logging.info(f"Listo. Archivos nuevos/actualizados: {n}. Log: {log_file}")


if __name__ == "__main__":
    main()
