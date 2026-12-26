"""
FASE 2 - LIMPIEZA Y MODELO
Proyecto: Comercio agroalimentario Japón–México (HS 01–24)

Entrada : data/raw/estat/EXP|IMP/AAAA/*.csv   (品別国別表, uno por año y sección HS, meses en columnas)
Salida  : data/clean/
            Fact_Trade.csv/.parquet -> todos los países, HS 01–24, una fila por mes/producto/país
            Fact_Trade_Mexico.csv   -> solo México (para revisar rápido en Excel)
            Dim_Product.csv, Dim_Country.csv, Dim_Calendar.csv, Dim_Flow.csv, Dim_FX.csv
            Check_Totals.csv        -> validaciones (suma de meses vs total anual, etc.)

Perspectiva: los datos son de la ADUANA DE JAPÓN.
  EXP = Japón exporta  -> México importa desde Japón
  IMP = Japón importa  -> México exporta a Japón   (el foco principal del proyecto)

Uso:
  python3 src/02_clean_trade.py
  python3 src/02_clean_trade.py --no-fx      (sin descargar tipo de cambio)
"""

import os
import re
import sys
import glob
import json
import argparse
import logging
from datetime import datetime

import numpy as np
import pandas as pd

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW_DIR = os.path.join(BASE_DIR, "data", "raw", "estat")
FX_DIR = os.path.join(BASE_DIR, "data", "raw", "fx")
CLEAN_DIR = os.path.join(BASE_DIR, "data", "clean")
REF_DIR = os.path.join(BASE_DIR, "reference")
LOG_DIR = os.path.join(BASE_DIR, "logs")
CONFIG_PATH = os.path.join(BASE_DIR, "config", "settings.json")

MONTHS_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MONTHS_ES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto",
             "Septiembre", "Octubre", "Noviembre", "Diciembre"]

# Capítulos HS 01–24 en español
CHAPTERS_ES = {
    "01": "Animales vivos", "02": "Carne y despojos comestibles",
    "03": "Pescados, crustáceos y moluscos", "04": "Lácteos, huevo y miel",
    "05": "Otros productos de origen animal", "06": "Plantas vivas y flores",
    "07": "Hortalizas", "08": "Frutas y frutos comestibles",
    "09": "Café, té, yerba mate y especias", "10": "Cereales",
    "11": "Productos de molinería, malta y almidones", "12": "Semillas oleaginosas y forrajes",
    "13": "Gomas, resinas y extractos vegetales", "14": "Materias trenzables vegetales",
    "15": "Grasas y aceites", "16": "Preparaciones de carne y pescado",
    "17": "Azúcares y confitería", "18": "Cacao y sus preparaciones",
    "19": "Preparaciones de cereales y pastelería", "20": "Preparaciones de hortalizas y frutas",
    "21": "Preparaciones alimenticias diversas", "22": "Bebidas, alcohol y vinagre",
    "23": "Residuos de la industria alimentaria y alimento para animales", "24": "Tabaco",
}
SECTION_ES = {**{f"{i:02d}": "I. Animales vivos y productos del reino animal" for i in range(1, 6)},
              **{f"{i:02d}": "II. Productos del reino vegetal" for i in range(6, 15)},
              "15": "III. Grasas y aceites",
              **{f"{i:02d}": "IV. Alimentos preparados, bebidas y tabaco" for i in range(16, 25)}}

# Capítulos y secciones en inglés (para el reporte en inglés)
CHAPTERS_EN = {
    "01": "Live animals", "02": "Meat & offal", "03": "Fish & seafood", "04": "Dairy, eggs & honey",
    "05": "Other animal products", "06": "Live plants & flowers", "07": "Vegetables", "08": "Fruits & nuts",
    "09": "Coffee, tea & spices", "10": "Cereals", "11": "Milling products", "12": "Oil seeds & fodder",
    "13": "Gums & plant extracts", "14": "Vegetable plaiting materials", "15": "Fats & oils",
    "16": "Meat & fish preparations", "17": "Sugars & confectionery", "18": "Cocoa",
    "19": "Cereal & bakery preparations", "20": "Fruit & vegetable preparations",
    "21": "Misc. food preparations", "22": "Beverages & spirits",
    "23": "Food residues & animal feed", "24": "Tobacco",
}
SECTION_EN = {**{f"{i:02d}": "I. Animal products" for i in range(1, 6)},
              **{f"{i:02d}": "II. Vegetable products" for i in range(6, 15)},
              "15": "III. Fats & oils",
              **{f"{i:02d}": "IV. Prepared foods, beverages & tobacco" for i in range(16, 25)}}

# Nombres en español de los socios más relevantes (el resto queda en inglés)
COUNTRY_ES = {
    "103": "Corea del Sur", "105": "China", "106": "Taiwán", "108": "Hong Kong", "110": "Vietnam",
    "111": "Tailandia", "112": "Singapur", "113": "Malasia", "117": "Filipinas", "118": "Indonesia",
    "123": "India", "147": "Emiratos Árabes Unidos", "205": "Reino Unido", "207": "Países Bajos",
    "208": "Bélgica", "210": "Francia", "213": "Alemania", "215": "Suiza", "217": "Portugal",
    "218": "España", "220": "Italia", "223": "Polonia", "224": "Rusia", "204": "Dinamarca",
    "202": "Noruega", "302": "Canadá", "304": "Estados Unidos", "305": "México",
    "306": "Guatemala", "307": "Honduras", "311": "Costa Rica", "312": "Panamá",
    "401": "Colombia", "406": "Ecuador", "407": "Perú", "409": "Chile", "410": "Brasil",
    "412": "Uruguay", "413": "Argentina", "551": "Sudáfrica", "601": "Australia",
    "606": "Nueva Zelanda",
}
AREA_ES = {"Asia": "Asia", "Middle East": "Medio Oriente", "Western Europe": "Europa Occidental",
           "Central and East Europe, Russia etc.": "Europa Central y del Este, Rusia",
           "North America": "Norteamérica", "Middle and South America": "Latinoamérica y Caribe",
           "Africa": "África", "Oceania": "Oceanía", "Special Area": "Área especial"}

UNIT_ES = {"KG": "Kilogramos", "MT": "Toneladas", "NO": "Unidades", "L": "Litros",
           "TH": "Miles de unidades", "DZ": "Docenas", "PR": "Pares", "KL": "Kilolitros",
           "GR": "Gramos", "SM": "Metros cuadrados", "CM": "Metros cúbicos", "": ""}


def setup_logging():
    os.makedirs(LOG_DIR, exist_ok=True)
    log_file = os.path.join(LOG_DIR, f"clean_{datetime.now():%Y%m%d}.log")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s",
                        handlers=[logging.FileHandler(log_file, encoding="utf-8"),
                                  logging.StreamHandler(sys.stdout)])
    return log_file


# ---------------------------------------------------------------------------
# 1. Lectura de archivos crudos
# ---------------------------------------------------------------------------
def file_metadata():
    """Une manifiesto (fecha de modificación) y catálogos (título del archivo en e-Stat).
    El estatus (確定/確報/速報) se asigna después POR MES con month_status(), porque un mismo
    archivo mezcla meses: p. ej. '(輸入 1-10月：確報、11月：輸入9桁速報)'."""
    meta = pd.DataFrame(columns=["resource_id", "last_modified", "title"])
    man_path = os.path.join(RAW_DIR, "_manifest.csv")
    if os.path.exists(man_path):
        meta = pd.read_csv(man_path, dtype=str)[["resource_id", "last_modified"]]
    cats = sorted(glob.glob(os.path.join(RAW_DIR, "_catalog_filtered_*.csv")))
    if cats:
        # Todos los catálogos (del más viejo al más nuevo) para conocer el título de cualquier archivo descargado
        cat = pd.concat([pd.read_csv(c, dtype=str)[["resource_id", "title"]] for c in cats], ignore_index=True)
        cat = cat.drop_duplicates("resource_id", keep="last")
        meta = meta.merge(cat, on="resource_id", how="outer")
    return meta.drop_duplicates("resource_id")


_STATUS_RE = re.compile(r"(\d{1,2})(?:-(\d{1,2}))?月[：:]([^、)）]+)")


def month_status(title, month):
    """Estatus de un mes según el título del archivo.
    '(輸入 1-10月：確報、11月：輸入9桁速報)' -> meses 1-10 = 確報, mes 11 = 速報."""
    if not isinstance(title, str):
        return np.nan
    for lo, hi, label in _STATUS_RE.findall(title):
        lo = int(lo); hi = int(hi) if hi else lo
        if lo <= month <= hi:
            for key in ("確定", "確々報", "確報", "速報"):
                if key in label:
                    return key
    m = re.search(r"(確定|確々報|確報|速報)", title)   # respaldo: primer estatus del título
    return m.group(1) if m else np.nan


def normalize_col(c):
    """Unifica nombres de columnas entre años: 'Value-Sept', 'value-june', 'Quantity1 - Jan' -> 'Value-Sep', etc."""
    c = c.strip()
    m = re.match(r"^\s*(quantity\s*1|quantity\s*2|value)\s*[-_ ]\s*([A-Za-z]+)\s*$", c, flags=re.I)
    if not m:
        return c
    kind = re.sub(r"\s+", "", m.group(1)).capitalize()
    per = m.group(2)[:3].capitalize()
    per = {"Apl": "Apr", "Jly": "Jul", "Agu": "Aug"}.get(per, per)   # abreviaturas antiguas de e-Stat (2015-2016)
    return f"{kind}-{'Year' if per == 'Yea' else per}"


def read_raw_file(path):
    """Lee un CSV de e-Stat (Shift-JIS) como texto para no perder ceros a la izquierda."""
    for enc in ("cp932", "utf-8-sig"):
        try:
            df = pd.read_csv(path, encoding=enc, dtype=str, skipinitialspace=True)
            break
        except UnicodeDecodeError:
            continue
    df.columns = [normalize_col(c) for c in df.columns]
    expected = [f"{q}-{m}" for m in MONTHS_EN for q in ("Quantity1", "Quantity2", "Value")]
    missing = [c for c in expected if c not in df.columns]
    if missing:
        logging.warning(f"{os.path.basename(path)}: faltan columnas {missing[:6]} | columnas: {list(df.columns)}")
    df["Source_File"] = os.path.basename(path)
    df["resource_id"] = os.path.splitext(os.path.basename(path))[0].split("_")[-1]
    return df


def load_raw(hs_lo, hs_hi):
    files = sorted(glob.glob(os.path.join(RAW_DIR, "*", "*", "*.csv")))
    files = [f for f in files if not os.path.basename(f).startswith("_")]
    if not files:
        sys.exit("No hay archivos en data/raw/estat. Corre primero 01_extract_estat.py")
    logging.info(f"Leyendo {len(files)} archivos crudos ...")
    df = pd.concat([read_raw_file(f) for f in files], ignore_index=True)

    # Limpieza de llaves
    df["HS9"] = df["HS"].str.replace("'", "", regex=False).str.strip().str.zfill(9)
    df["Country_Code"] = df["Country"].str.strip()
    df["Flow"] = df["Exp or Imp"].str.strip().map({"1": "EXP", "2": "IMP"})
    df["Year"] = pd.to_numeric(df["Year"], errors="coerce").astype("Int64")
    for u in ("Unit1", "Unit2"):
        df[u] = df[u].fillna("").str.strip()

    ch = pd.to_numeric(df["HS9"].str[:2], errors="coerce")
    df = df[ch.between(hs_lo, hs_hi) & df["Flow"].notna()]
    logging.info(f"Filas anuales (todos los países, HS {hs_lo:02d}-{hs_hi:02d}): {len(df):,}")
    return df


# ---------------------------------------------------------------------------
# 2. De ancho (meses en columnas) a largo (una fila por mes)
# ---------------------------------------------------------------------------
def to_long(df):
    keys = ["Flow", "Year", "HS9", "Country_Code", "Unit1", "Unit2", "Source_File", "resource_id",
            "last_modified", "title"]
    parts = []
    for i, m in enumerate(MONTHS_EN, start=1):
        p = df[keys].copy()
        p["Month_Num"] = i
        p["Quantity1"] = pd.to_numeric(df[f"Quantity1-{m}"], errors="coerce")
        p["Quantity2"] = pd.to_numeric(df[f"Quantity2-{m}"], errors="coerce")
        p["Value_kJPY"] = pd.to_numeric(df[f"Value-{m}"], errors="coerce")
        parts.append(p)
    long = pd.concat(parts, ignore_index=True)
    # Quitar meses sin comercio (y meses aún no publicados del año en curso)
    long = long[(long[["Quantity1", "Quantity2", "Value_kJPY"]].fillna(0) != 0).any(axis=1)]
    return long


def latest_version(df, meta):
    """Por cada (Flow, Year) se queda SOLO con la versión más reciente publicada.
    Cada publicación de e-Stat trae el año completo (ene..mes), así que las versiones viejas
    sobran. Quedarse con la versión completa (y no fila por fila) evita 'filas zombie':
    productos que la revisión eliminó pero que seguirían vivos desde un archivo viejo."""
    df = df.merge(meta[["resource_id", "last_modified", "title"]], on="resource_id", how="left")
    df["last_modified"] = df["last_modified"].fillna("")
    newest = df.groupby(["Flow", "Year"])["last_modified"].transform("max")
    old = (df["last_modified"] != newest).sum()
    if old:
        logging.info(f"Filas de versiones anteriores descartadas: {old:,}")
    return df[df["last_modified"] == newest].copy()


def dedupe_revisions(long):
    """Seguro adicional: si quedara una llave repetida dentro de la misma versión, se queda la última."""
    k = ["Flow", "Year", "Month_Num", "HS9", "Country_Code"]
    before = len(long)
    long = long.drop_duplicates(k, keep="last")
    if before != len(long):
        logging.warning(f"Llaves repetidas dentro de la versión vigente: {before - len(long):,}")
    return long


# ---------------------------------------------------------------------------
# 3. Tipo de cambio (FRED, promedio mensual) - opcional
# ---------------------------------------------------------------------------
def load_fx(use_internet=True):
    """JPY por USD (EXJPUS) y MXN por USD (EXMXUS), promedios mensuales de la Reserva Federal."""
    os.makedirs(FX_DIR, exist_ok=True)
    series = {"EXJPUS": "JPY_per_USD", "EXMXUS": "MXN_per_USD"}
    out = None
    for sid, col in series.items():
        cache = os.path.join(FX_DIR, f"{sid}.csv")
        if use_internet:
            try:
                fx = pd.read_csv(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}")
                fx.to_csv(cache, index=False)
            except Exception as e:  # sin internet: usa la copia local si existe
                logging.warning(f"No se pudo descargar {sid} ({e}); se usa la copia local si existe.")
        if not os.path.exists(cache):
            logging.warning(f"Sin tipo de cambio {sid}: las columnas en {col[:3]} quedarán vacías.")
            continue
        fx = pd.read_csv(cache)
        fx.columns = ["Date", col]
        fx["Date"] = pd.to_datetime(fx["Date"])
        fx[col] = pd.to_numeric(fx[col], errors="coerce")
        out = fx if out is None else out.merge(fx, on="Date", how="outer")
    return out


def add_fx(long, fx):
    long["Value_JPY"] = long["Value_kJPY"] * 1000          # e-Stat reporta en miles de yenes
    if fx is None:
        long["Value_USD"] = np.nan
        long["Value_MXN"] = np.nan
        long["FX_Estimated"] = True
        return long, pd.DataFrame()
    cal = pd.DataFrame({"Date": pd.date_range(min(long["Date"].min(), fx["Date"].min()),
                                              long["Date"].max(), freq="MS")})
    fx = cal.merge(fx, on="Date", how="left").sort_values("Date")
    fx["FX_Estimated"] = fx[["JPY_per_USD", "MXN_per_USD"]].isna().any(axis=1)
    fx[["JPY_per_USD", "MXN_per_USD"]] = fx[["JPY_per_USD", "MXN_per_USD"]].ffill()  # meses sin dato: último disponible
    long = long.merge(fx, on="Date", how="left")
    long["Value_USD"] = long["Value_JPY"] / long["JPY_per_USD"]
    long["Value_MXN"] = long["Value_USD"] * long["MXN_per_USD"]
    return long.drop(columns=["JPY_per_USD", "MXN_per_USD"]), fx


# ---------------------------------------------------------------------------
# 4. Dimensiones
# ---------------------------------------------------------------------------
def build_dim_product(hs_codes):
    d = pd.DataFrame({"HS9": sorted(hs_codes)})
    d["HS6"], d["HS4"], d["HS2"] = d["HS9"].str[:6], d["HS9"].str[:4], d["HS9"].str[:2]
    d["Chapter_ES"] = d["HS2"].map(CHAPTERS_ES)
    d["Chapter_Label"] = d["HS2"] + " - " + d["Chapter_ES"]
    d["Section_ES"] = d["HS2"].map(SECTION_ES)
    ref_path = os.path.join(REF_DIR, "hs_descriptions_en.csv")
    if os.path.exists(ref_path):
        ref = pd.read_csv(ref_path, dtype=str)
        names = dict(zip(ref["HS_Code"], ref["Description_EN"]))
        d["HS4_Desc_EN"] = d["HS4"].map(names)
        d["HS6_Desc_EN"] = d["HS6"].map(names)
        # Si el HS6 cambió de versión (2017→2022) y no tiene nombre, usar el del HS4
        d["HS6_Desc_EN"] = d["HS6_Desc_EN"].fillna(d["HS4_Desc_EN"])
    # Columnas en inglés AL FINAL (Power BI lee los CSV con número fijo de columnas)
    d["Chapter_EN"] = d["HS2"].map(CHAPTERS_EN)
    d["Chapter_Label_EN"] = d["HS2"] + " - " + d["Chapter_EN"]
    d["Section_EN"] = d["HS2"].map(SECTION_EN)
    return d


def build_dim_country(codes):
    ref = pd.read_csv(os.path.join(REF_DIR, "country_codes_japan_customs.csv"), dtype=str)
    d = pd.DataFrame({"Country_Code": sorted(codes)}).merge(ref, on="Country_Code", how="left")
    d["Country_EN"] = d["Country_EN"].fillna("Código " + d["Country_Code"])
    d["Country_ES"] = d["Country_Code"].map(COUNTRY_ES).fillna(d["Country_EN"])
    d["Area_ES"] = d["Area_EN"].map(AREA_ES).fillna("Sin clasificar")
    d["Is_Mexico"] = np.where(d["Country_Code"] == "305", "Sí", "No")
    return d


def build_dim_calendar(dates):
    d = pd.DataFrame({"Date": pd.date_range(dates.min(), dates.max(), freq="MS")})
    d["Year"], d["Month_Num"] = d["Date"].dt.year, d["Date"].dt.month
    d["Month"] = d["Month_Num"].map(lambda m: MONTHS_ES[m - 1])
    d["Quarter"] = "T" + d["Date"].dt.quarter.astype(str)
    d["Year_Month"] = d["Date"].dt.strftime("%Y-%m")
    return d


DIM_FLOW = pd.DataFrame({
    "Flow": ["EXP", "IMP"],
    "Flow_JP_ES": ["Exportación de Japón", "Importación de Japón"],
    "Flow_MX_ES": ["México importa de Japón", "México exporta a Japón"],
    "Valuation": ["FOB", "CIF"],
    "Flow_JP_EN": ["Japan exports", "Japan imports"],
    "Flow_MX_EN": ["Mexico imports from Japan", "Mexico exports to Japan"],
})


# ---------------------------------------------------------------------------
# 5. Validaciones
# ---------------------------------------------------------------------------
def checks(raw, long):
    rows = []
    # a) Suma de los 12 meses = columna Value-Year (por archivo)
    raw_year = pd.to_numeric(raw["Value-Year"], errors="coerce").groupby([raw["Flow"], raw["Year"]]).sum()
    long_year = long.groupby(["Flow", "Year"])["Value_kJPY"].sum()
    comp = pd.concat([raw_year.rename("Value_Year_File"), long_year.rename("Sum_Months")], axis=1).reset_index()
    comp["Difference"] = comp["Value_Year_File"] - comp["Sum_Months"]
    comp["Check"] = "Monthly sum = annual total (JPY thousands, all countries)"
    rows.append(comp)
    # b) Totales México por año (para comparar con MAFF / Aduana)
    mx = long[long["Country_Code"] == "305"].groupby(["Flow", "Year"])["Value_kJPY"].sum().reset_index()
    mx = mx.rename(columns={"Value_kJPY": "Sum_Months"})
    mx["Check"] = "Mexico total (JPY thousands) - compare with MAFF"
    rows.append(mx)
    return pd.concat(rows, ignore_index=True)


# ---------------------------------------------------------------------------
# Principal
# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-fx", action="store_true", help="no descargar tipo de cambio")
    args = ap.parse_args()
    log_file = setup_logging()

    with open(CONFIG_PATH, encoding="utf-8") as f:
        cfg = json.load(f)
    hs_lo, hs_hi = cfg.get("hs_chapters", [1, 24])
    os.makedirs(CLEAN_DIR, exist_ok=True)

    raw = latest_version(load_raw(hs_lo, hs_hi), file_metadata())
    long = dedupe_revisions(to_long(raw))
    # Estatus por mes (no por archivo)
    pairs = long[["title", "Month_Num"]].drop_duplicates()
    pairs["status_jp"] = [month_status(t, m) for t, m in zip(pairs["title"], pairs["Month_Num"])]
    long = long.merge(pairs, on=["title", "Month_Num"], how="left")
    long["Date"] = pd.to_datetime(dict(year=long["Year"].astype(int), month=long["Month_Num"], day=1))

    # Peso estandarizado en kg (útil para precios unitarios)
    q2kg = np.select([long["Unit2"] == "KG", long["Unit2"] == "MT"],
                     [long["Quantity2"], long["Quantity2"] * 1000], np.nan)
    q1kg = np.select([long["Unit1"] == "KG", long["Unit1"] == "MT"],
                     [long["Quantity1"], long["Quantity1"] * 1000], np.nan)
    long["Weight_KG"] = np.where(~np.isnan(q2kg), q2kg, q1kg)

    fx = None if args.no_fx else load_fx()
    long, dim_fx = add_fx(long, fx)

    status_map = {"確定": "Definitivo", "確々報": "Revisado final", "確報": "Revisado", "速報": "Preliminar"}
    long["Status"] = long["status_jp"].map(status_map).fillna("Sin dato")
    long["Status_EN"] = long["status_jp"].map({"確定": "Final", "確々報": "Final (revised)",
                                               "確報": "Revised", "速報": "Preliminary"}).fillna("No data")

    fact_cols = ["Date", "Year", "Month_Num", "Flow", "HS9", "Country_Code",
                 "Quantity1", "Unit1", "Quantity2", "Unit2", "Weight_KG",
                 "Value_JPY", "Value_USD", "Value_MXN", "Status", "Status_EN", "Source_File"]
    fact = long[fact_cols].sort_values(["Date", "Flow", "HS9", "Country_Code"]).reset_index(drop=True)
    fact["Year"] = fact["Year"].astype(int)

    # Guardar
    fact.to_csv(os.path.join(CLEAN_DIR, "Fact_Trade.csv"), index=False, encoding="utf-8-sig")
    try:
        fact.to_parquet(os.path.join(CLEAN_DIR, "Fact_Trade.parquet"), index=False)
    except ImportError:
        logging.warning("pyarrow no instalado: solo se generó Fact_Trade.csv")
    fact[fact["Country_Code"] == "305"].to_csv(os.path.join(CLEAN_DIR, "Fact_Trade_Mexico.csv"),
                                               index=False, encoding="utf-8-sig")
    build_dim_product(fact["HS9"].unique()).to_csv(os.path.join(CLEAN_DIR, "Dim_Product.csv"), index=False, encoding="utf-8-sig")
    build_dim_country(fact["Country_Code"].unique()).to_csv(os.path.join(CLEAN_DIR, "Dim_Country.csv"), index=False, encoding="utf-8-sig")
    build_dim_calendar(fact["Date"]).to_csv(os.path.join(CLEAN_DIR, "Dim_Calendar.csv"), index=False, encoding="utf-8-sig")
    DIM_FLOW.to_csv(os.path.join(CLEAN_DIR, "Dim_Flow.csv"), index=False, encoding="utf-8-sig")
    if not dim_fx.empty:
        dim_fx.to_csv(os.path.join(CLEAN_DIR, "Dim_FX.csv"), index=False, encoding="utf-8-sig")
    chk = checks(raw, long)
    chk.to_csv(os.path.join(CLEAN_DIR, "Check_Totals.csv"), index=False, encoding="utf-8-sig")

    # Resumen en pantalla
    mx = fact[fact["Country_Code"] == "305"]
    logging.info(f"Fact_Trade: {len(fact):,} filas | México: {len(mx):,} filas | "
                 f"{fact['Date'].min():%Y-%m} a {fact['Date'].max():%Y-%m}")
    bad = chk[(chk["Check"].str.startswith("Monthly")) & (chk["Difference"].abs() > 0)]
    logging.info("Validación suma de meses vs total anual: " + ("OK" if bad.empty else f"{len(bad)} diferencias, revisa Check_Totals.csv"))
    summary = (mx.groupby(["Year", "Flow"])["Value_USD" if mx["Value_USD"].notna().any() else "Value_JPY"]
                 .sum().unstack().div(1e6).round(1))
    logging.info("México por año (millones; USD si hay tipo de cambio, si no JPY):\n" + summary.to_string())
    logging.info(f"Listo. Archivos en data/clean/. Log: {log_file}")


if __name__ == "__main__":
    main()
