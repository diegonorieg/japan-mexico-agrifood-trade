#!/usr/bin/env python3
"""Generates the monthly Mexico-Japan agrifood note (Markdown + LinkedIn text + charts).
Usage: python3 src/05_monthly_note.py            (DATA_DIR=data/clean, REPORTS_DIR=reports)
Output: reports/YYYY-MM/{note.md, linkedin.txt, chart*.png, table1.png, metrics.json}
Review reports/YYYY-MM/note.md, fill Section V and the LinkedIn link, then publish."""
import os, re, json, importlib.util
from pathlib import Path
import numpy as np, pandas as pd
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt

DATA = Path(os.environ.get("DATA_DIR", "data/clean"))
REPORTS = Path(os.environ.get("REPORTS_DIR", "reports"))
TPL = Path(__file__).parent / "templates"
MX = "305"
MON = ["January","February","March","April","May","June","July","August","September","October","November","December"]
C_MX, C_OTHER, C_PREV = "#006847", "#9AA5B1", "#C8CED6"

# ---------- data ----------
_pq = DATA / "Fact_Trade.parquet"
f = pd.read_parquet(_pq) if _pq.exists() else pd.read_csv(DATA / "Fact_Trade.csv", dtype={"HS9": str, "Country_Code": str})
f["Date"] = pd.to_datetime(f["Date"])
f["HS4"] = f["HS9"].str[:4]
f["idx"] = f["Year"] * 12 + f["Month_Num"] - 1
prod = pd.read_csv(DATA / "Dim_Product.csv", dtype=str).drop_duplicates("HS4").set_index("HS4")["HS4_Desc_EN"]
SHORT = {}
_p = Path(__file__).parent / "03_monthly_note.py"
if _p.exists():
    _spec = importlib.util.spec_from_file_location("note03", _p); _m = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_m); SHORT = getattr(_m, "SHORT_NAMES", {})
def short(h):
    if h in SHORT: return SHORT[h]
    t = str(prod.get(h, h)).split(";")[0].strip()
    return t[:38].rsplit(" ", 1)[0] + "…" if len(t) > 40 else t
ctry = pd.read_csv(DATA / "Dim_Country.csv", dtype=str).set_index("Country_Code")["Country_EN"]

last = f["Date"].max(); Y, M = last.year, last.month
cur_idx = Y * 12 + M - 1
imp = f[f.Flow == "IMP"]                     # Japan imports
mx_imp = imp[imp.Country_Code == MX]         # Mexico -> Japan
mx_exp = f[(f.Flow == "EXP") & (f.Country_Code == MX)]   # Japan -> Mexico

def ytd(df, y): return df[(df.Year == y) & (df.Month_Num <= M)]
def pct(a, b): return (a / b - 1) * 100 if b else np.nan
def musd(x): return f"{x/1e6:,.1f}"
def chg(p): return "n/a" if pd.isna(p) else f"{p:+.1f}%"
def per(m, y): return f"January {y}" if m == 1 else f"January–{MON[m-1]} {y}"
def verb(p, up="increased", down="decreased"): return up if p > 0 else down if p < 0 else "was unchanged"
def nm(h): return f"{short(h)} ({h})"

# ---------- metrics ----------
c, p = ytd(mx_imp, Y), ytd(mx_imp, Y - 1)
usd_c, usd_p = c.Value_USD.sum(), p.Value_USD.sum()
jpy_c, jpy_p = c.Value_JPY.sum(), p.Value_JPY.sum()
t_c, t_p = c.Weight_KG.sum() / 1e3, p.Weight_KG.sum() / 1e3
d_usd, d_jpy, d_t = pct(usd_c, usd_p), pct(jpy_c, jpy_p), pct(t_c, t_p)

m_c = mx_imp[(mx_imp.Year == Y) & (mx_imp.Month_Num == M)].Value_USD.sum()
m_p = mx_imp[(mx_imp.Year == Y - 1) & (mx_imp.Month_Num == M)].Value_USD.sum()
d_m = pct(m_c, m_p)

r12 = mx_imp[(mx_imp.idx > cur_idx - 12) & (mx_imp.idx <= cur_idx)].Value_USD.sum()
r12p = mx_imp[(mx_imp.idx > cur_idx - 24) & (mx_imp.idx <= cur_idx - 12)].Value_USD.sum()

jp_c = ytd(imp, Y); jp_tot = jp_c.Value_USD.sum()
share = usd_c / jp_tot * 100
sup = jp_c.groupby("Country_Code").Value_USD.sum().sort_values(ascending=False)
rank = int(list(sup.index).index(MX)) + 1 if MX in sup.index else None
jp_tot_p = ytd(imp, Y - 1).Value_USD.sum(); share_p = usd_p / jp_tot_p * 100

px_c, px_p = usd_c / (c.Weight_KG.sum() or np.nan), usd_p / (p.Weight_KG.sum() or np.nan)

cur = c.groupby("HS4").Value_USD.sum(); prv = p.groupby("HS4").Value_USD.sum()
tab = pd.DataFrame({"cur": cur, "prev": prv}).fillna(0); tab["delta"] = tab.cur - tab.prev
top = tab.sort_values("cur", ascending=False).head(5)
conc5 = top.cur.sum() / usd_c * 100
mk = jp_c.groupby(["HS4", "Country_Code"]).Value_USD.sum()
mk_tot = mk.groupby(level="HS4").sum(); mk_rank = mk.groupby(level="HS4").rank(ascending=False, method="min")
def hs_share(h): return cur.get(h, 0) / mk_tot.get(h, np.nan) * 100
def hs_rank(h): return int(mk_rank.get((h, MX), np.nan)) if (h, MX) in mk_rank.index else None
gain = tab[tab.delta > 0].sort_values("delta", ascending=False).head(3)
loss = tab[tab.delta < 0].sort_values("delta").head(3)

e_c, e_p = ytd(mx_exp, Y).Value_USD.sum(), ytd(mx_exp, Y - 1).Value_USD.sum()
d_e = pct(e_c, e_p); balance = usd_c - e_c

scol = "Status_EN" if "Status_EN" in f.columns else "Status"
status = sorted(f[(f.Date == last) & (f.Flow == "IMP") & (f.Country_Code == MX)][scol].dropna().unique())  # estatus de las cifras de México (importaciones de Japón)
status_note = (f"Figures for {MON[M-1]} {Y} are marked {', '.join(status)} by Japan Customs and may be revised."
               if status else "Status flags not available.")

def mover(h, r):
    return f"{nm(h)}: {'new' if r.prev == 0 else chg(pct(r.cur, r.prev))} ({'+' if r.delta>0 else '−'}USD {abs(r.delta)/1e6:,.1f} million)"

# ---------- text blocks ----------
P_YTD, P_YTD_P = per(M, Y), per(M, Y - 1)
fx = (np.sign(d_usd) != np.sign(d_jpy)) and not (pd.isna(d_usd) or pd.isna(d_jpy))
ctx = {
 "HEADLINE": f"Mexico's agrifood exports to Japan {verb(d_usd)} {abs(d_usd):.1f} percent in {P_YTD}",
 "MONTH_NAME": MON[M-1], "YEAR": Y, "LAST_MONTH": f"{MON[M-1]} {Y}",
 "PERIOD_YTD": P_YTD, "PERIOD_YTD_PREV": P_YTD_P,
 "PERIOD_36M": f"{MON[(cur_idx-35)%12]} {(cur_idx-35)//12}–{MON[M-1]} {Y}",
 "B1": f"In {P_YTD}, Japan imported USD {musd(usd_c)} million of agrifood products from Mexico, {chg(d_usd)} vs {P_YTD_P} (JPY: {chg(d_jpy)}; volume: {chg(d_t)}).",
 "B2": f"In {MON[M-1]} alone, imports reached USD {musd(m_c)} million, {chg(d_m)} year on year.",
 "B3": f"{nm(top.index[0])} accounted for {top.cur.iloc[0]/usd_c*100:.1f}% of the total; the top five products represented {conc5:.1f}%.",
 "B4": f"Mexico supplied {share:.1f}% of Japan's agrifood imports ({share-share_p:+.1f} pp vs last year), ranking #{rank} among suppliers." if rank else "",
 "INTRO": (f"This note summarizes Mexico–Japan agrifood trade (HS chapters 01–24) with Japan Customs data published through {MON[M-1]} {Y}. "
           f"The comparison uses the same months of consecutive years ({P_YTD} vs {P_YTD_P}). "
           f"Values are in US dollars unless stated otherwise."),
 "S1_TEXT": (f"In {P_YTD}, Japan's agrifood imports from Mexico {verb(d_usd)} {abs(d_usd):.1f}% to USD {musd(usd_c)} million "
             f"({chg(d_jpy)} in yen terms). Volume {verb(d_t, 'rose', 'fell')} {abs(d_t):.1f}% to {t_c:,.0f} tonnes, and the average unit value was "
             f"USD {px_c:.2f} per kg ({chg(pct(px_c, px_p))}). "
             + (f"USD and JPY point in opposite directions, so part of the movement reflects the exchange rate. " if fx else "")
             + f"In the last 12 months (to {MON[M-1]} {Y}), imports totaled USD {musd(r12)} million, {chg(pct(r12, r12p))} vs the previous 12 months."),
 "S2_TEXT": (f"The top five products (HS4) concentrated {conc5:.1f}% of the total. "
             + ("Largest gains: " + "; ".join(mover(h, r) for h, r in gain.iterrows()) + ". " if len(gain) else "")
             + ("Largest declines: " + "; ".join(mover(h, r) for h, r in loss.iterrows()) + "." if len(loss) else "")),
 "S3_TEXT": (f"Mexico held {share:.1f}% of Japan's agrifood imports in {P_YTD} ({share_p:.1f}% a year earlier), "
             + (f"ranking #{rank} among suppliers. " if rank else ". ")
             + "The leading suppliers were " + ", ".join(f"{ctry.get(k, k)} (USD {v/1e9:,.1f} billion)" for k, v in sup.head(3).items()) + ". "
             + "In the top products, Mexico's position is: " + "; ".join(
                 f"{short(h)} #{hs_rank(h)} ({hs_share(h):.1f}% share)" for h in top.index if hs_rank(h)) + "."),
 "S4_TEXT": (f"Japan's agrifood exports to Mexico were USD {musd(e_c)} million in {P_YTD} ({chg(d_e)}). "
             f"The agrifood balance was {'in favor of Mexico' if balance>0 else 'in favor of Japan'}, at USD {abs(balance)/1e6:,.1f} million."),
 "ANALYST_NOTE": "[TODO: 2–3 sentences. What explains the movements (exchange rate, prices, policy, harvest, demand)? Cite MAFF / INEGI context if relevant.]",
 "STATUS_NOTE": status_note,
 "LI_HOOK": "[TODO: one-line takeaway or question for the audience]", "LINK": "[TODO: link]",
}

# ---------- charts ----------
out = REPORTS / f"{Y}-{M:02d}"; out.mkdir(parents=True, exist_ok=True)
plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False})

mm = mx_imp.groupby("idx").Value_USD.sum().reindex(range(cur_idx - 35 - 11, cur_idx + 1), fill_value=0) / 1e6
ma = mm.rolling(12).mean().iloc[-36:]; mm = mm.iloc[-36:]
labels = [f"{MON[i % 12][:3]}\n{i//12}" if (i % 12 == 0 or i == mm.index[0]) else "" for i in mm.index]
fig, ax = plt.subplots(figsize=(9, 4)); ax.bar(range(36), mm.values, color=C_OTHER, label="Monthly")
ax.plot(range(36), ma.values, color=C_MX, lw=2.2, label="12-month moving average")
ax.set_xticks(range(36)); ax.set_xticklabels(labels); ax.legend(frameon=False); fig.tight_layout()
fig.savefig(out / "chart1.png", dpi=200); plt.close(fig)

t8 = tab.sort_values("cur", ascending=False).head(8).iloc[::-1]
fig, ax = plt.subplots(figsize=(9, 4.5)); y = np.arange(len(t8))
ax.barh(y + .2, t8.prev / 1e6, .4, color=C_PREV, label=P_YTD_P); ax.barh(y - .2, t8.cur / 1e6, .4, color=C_MX, label=P_YTD)
ax.set_yticks(y); ax.set_yticklabels([f"{short(h)} ({h})" for h in t8.index], fontsize=8.5)
ax.legend(frameon=False); fig.tight_layout(); fig.savefig(out / "chart2.png", dpi=200); plt.close(fig)

s8 = sup.head(8).iloc[::-1]
if MX not in s8.index: s8 = pd.concat([sup[[MX]], s8.iloc[1:]]) if MX in sup.index else s8
fig, ax = plt.subplots(figsize=(9, 4))
ax.barh([ctry.get(k, k) for k in s8.index], s8.values / 1e9, color=[C_MX if k == MX else C_OTHER for k in s8.index])
fig.tight_layout(); fig.savefig(out / "chart3.png", dpi=200); plt.close(fig)

# ---------- table 1 ----------
rows = [[nm(h), musd(r.prev), musd(r.cur), chg(pct(r.cur, r.prev)), f"{hs_share(h):.1f}%", f"#{hs_rank(h)}" if hs_rank(h) else "–"] for h, r in top.iterrows()]
head = ["Product (HS4)", f"{P_YTD_P}\nUSD M", f"{P_YTD}\nUSD M", "Change", "Share of\nJapan imports", "MX rank"]
md = "| " + " | ".join(h.replace("\n", " ") for h in head) + " |\n|" + "---|" * len(head) + "\n" + "\n".join("| " + " | ".join(r) + " |" for r in rows)
fig, ax = plt.subplots(figsize=(9, 2.6)); ax.axis("off")
tb = ax.table(cellText=rows, colLabels=head, loc="center", cellLoc="center"); tb.auto_set_font_size(False); tb.set_fontsize(8.5); tb.scale(1, 1.6)
tb.auto_set_column_width(list(range(6)))
for (r, cc), cell in tb.get_celld().items():
    cell.set_edgecolor("#DDD")
    if r == 0: cell.set_facecolor(C_MX); cell.set_text_props(color="white", weight="bold")
fig.savefig(out / "table1.png", dpi=200, bbox_inches="tight"); plt.close(fig)
ctx.update({"CHART1": "chart1.png", "CHART2": "chart2.png", "CHART3": "chart3.png", "TABLE1": "table1.png", "TABLE1_MD": md})

# ---------- render ----------
def render(name, dst):
    t = (TPL / name).read_text(encoding="utf-8")
    (out / dst).write_text(re.sub(r"\{\{(\w+)\}\}", lambda m: str(ctx[m.group(1)]), t), encoding="utf-8")
render("note_en.md", "note.md"); render("linkedin_en.txt", "linkedin.txt")
(out / "metrics.json").write_text(json.dumps({k: str(v) for k, v in ctx.items()}, indent=1, ensure_ascii=False), encoding="utf-8")
print(f"OK -> {out}  | pending TODOs: ANALYST_NOTE, LI_HOOK, LINK")
