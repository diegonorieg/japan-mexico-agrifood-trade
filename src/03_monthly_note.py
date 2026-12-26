"""
MONTHLY NOTE - Mexico agri-food exports to Japan
Reads data/clean (output of 02_clean_trade.py) and writes an English summary for the
latest month with data:  reports/AAAA-MM_Mexico_Japan_Note.md

Usage:  python3 src/03_monthly_note.py
"""
import os
import pandas as pd

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLEAN = os.path.join(BASE_DIR, "data", "clean")
REPORTS = os.path.join(BASE_DIR, "reports")
MX = "305"


# Short, presentation-friendly names for Mexico's main HS4 products
SHORT_NAMES = {
    "0201": "Beef, fresh or chilled", "0202": "Beef, frozen", "0203": "Pork",
    "0206": "Edible offal (beef, pork)", "0207": "Poultry meat", "0302": "Fresh fish (incl. tuna)",
    "0303": "Frozen fish", "0304": "Fish fillets", "0306": "Crustaceans (shrimp)", "0307": "Molluscs (squid, octopus)",
    "0407": "Eggs", "0409": "Honey", "0603": "Cut flowers", "0703": "Onions & garlic", "0709": "Vegetables (incl. asparagus)",
    "0710": "Frozen vegetables", "0712": "Dried vegetables", "0713": "Dried legumes", "0714": "Root vegetables",
    "0801": "Coconuts & cashews", "0802": "Nuts (incl. pecans)", "0803": "Bananas",
    "0804": "Avocados, mangoes & other fruit", "0805": "Citrus (incl. limes)", "0806": "Grapes",
    "0807": "Melons & papayas", "0810": "Other fresh fruit (berries)", "0811": "Frozen fruit",
    "0813": "Dried fruit", "0901": "Coffee", "0904": "Peppers & chili (dried)", "0910": "Ginger & spices",
    "1005": "Maize (corn)", "1201": "Soybeans", "1207": "Oil seeds (incl. sesame)", "1209": "Seeds for sowing",
    "1212": "Seaweed & other plant products", "1302": "Plant extracts", "1515": "Vegetable oils",
    "1602": "Prepared meat", "1604": "Prepared fish (tuna)", "1605": "Prepared seafood", "1701": "Cane sugar",
    "1704": "Sugar confectionery", "1806": "Chocolate", "1905": "Bakery products",
    "2001": "Pickled vegetables", "2005": "Prepared vegetables", "2007": "Jams & fruit purees",
    "2008": "Prepared fruit & nuts", "2009": "Fruit & vegetable juices", "2101": "Coffee & tea extracts",
    "2103": "Sauces & condiments", "2106": "Food preparations n.e.c.", "2203": "Beer",
    "2204": "Wine", "2208": "Spirits (incl. tequila)", "2309": "Animal feed", "2401": "Tobacco, raw",
    "2402": "Cigars & cigarettes",
}


def short_name(hs4, desc):
    """Short name if available; otherwise the official text cut at a clean point."""
    if hs4 in SHORT_NAMES:
        return SHORT_NAMES[hs4]
    text = (desc or "").split(";")[0].strip()
    if len(text) > 40:
        text = text[:40].rsplit(" ", 1)[0].rstrip(",") + "…"
    return text or "Other"


def pct(a, b):
    return (a / b - 1) * 100 if b else float("nan")


def fmt_usd(x):
    return f"{'-' if x < 0 else ''}US${abs(x) / 1e6:,.1f}M"


def fmt_pct(x):
    return "n/a" if pd.isna(x) else f"{x:+.1f}%"


def main():
    path = os.path.join(CLEAN, "Fact_Trade.parquet")
    fact = pd.read_parquet(path) if os.path.exists(path) else pd.read_csv(
        os.path.join(CLEAN, "Fact_Trade.csv"), dtype={"HS9": str, "Country_Code": str}, parse_dates=["Date"])
    fact["Date"] = pd.to_datetime(fact["Date"])
    fact["HS4"] = fact["HS9"].str[:4]
    prod = pd.read_csv(os.path.join(CLEAN, "Dim_Product.csv"), dtype=str)
    names = prod.drop_duplicates("HS4").set_index("HS4")["HS4_Desc_EN"].fillna("")

    last = fact["Date"].max()
    y, m = last.year, last.month
    imp = fact[fact["Flow"] == "IMP"]
    mx = imp[imp["Country_Code"] == MX]
    jp_to_mx = fact[(fact["Flow"] == "EXP") & (fact["Country_Code"] == MX)]

    def month_val(df, d):
        return df.loc[df["Date"] == d, "Value_USD"].sum()

    def ytd(df, year):
        return df[(df["Date"].dt.year == year) & (df["Date"].dt.month <= m)]

    lm = month_val(mx, last)
    ly = month_val(mx, last - pd.DateOffset(years=1))
    pm = month_val(mx, last - pd.DateOffset(months=1))
    ytd_cur, ytd_py = ytd(mx, y)["Value_USD"].sum(), ytd(mx, y - 1)["Value_USD"].sum()
    share_cur = ytd_cur / ytd(imp, y)["Value_USD"].sum() * 100
    share_py = ytd_py / ytd(imp, y - 1)["Value_USD"].sum() * 100 if ytd_py else float("nan")
    tons_cur = ytd(mx, y)["Weight_KG"].sum() / 1000
    tons_py = ytd(mx, y - 1)["Weight_KG"].sum() / 1000

    # Products: YTD vs previous YTD by HS4
    p = pd.concat([ytd(mx, y).groupby("HS4")["Value_USD"].sum().rename("cur"),
                   ytd(mx, y - 1).groupby("HS4")["Value_USD"].sum().rename("py")], axis=1).fillna(0)
    p["delta"] = p["cur"] - p["py"]
    p["growth"] = p.apply(lambda r: pct(r["cur"], r["py"]), axis=1)
    p["name"] = p.index.map(lambda h: f"{short_name(h, names.get(h, ''))} ({h})")
    top = p.sort_values("cur", ascending=False).head(5)
    gainers = p[p["delta"] > 0].sort_values("delta", ascending=False).head(3)
    losers = p[p["delta"] < 0].sort_values("delta").head(3)

    jm_cur, jm_py = ytd(jp_to_mx, y)["Value_USD"].sum(), ytd(jp_to_mx, y - 1)["Value_USD"].sum()
    status_col = "Status_EN" if "Status_EN" in fact.columns else "Status"
    prelim = fact.loc[fact["Date"].dt.year == y, status_col].isin(
        ["Preliminary", "Revised", "Final (revised)", "Preliminar", "Revisado", "Revisado final"]).any()

    period = last.strftime("%B %Y")
    lines = [
        f"# Mexico–Japan Agri-food Trade · {period}",
        "",
        f"**Headline.** In {period}, Mexico exported {fmt_usd(lm)} of agri-food products to Japan "
        f"({fmt_pct(pct(lm, ly))} vs. {last.strftime('%B')} {y - 1}; {fmt_pct(pct(lm, pm))} vs. previous month). "
        f"Year-to-date (Jan–{last.strftime('%b')}) exports reach {fmt_usd(ytd_cur)} ({fmt_pct(pct(ytd_cur, ytd_py))}).",
        "",
        "## Key figures (YTD)",
        "| Indicator | " + f"{y} YTD | {y - 1} YTD | Change |",
        "|---|---|---|---|",
        f"| Exports to Japan (USD) | {fmt_usd(ytd_cur)} | {fmt_usd(ytd_py)} | {fmt_pct(pct(ytd_cur, ytd_py))} |",
        f"| Volume (tons) | {tons_cur:,.0f} | {tons_py:,.0f} | {fmt_pct(pct(tons_cur, tons_py))} |",
        f"| Mexico share of Japan's imports | {share_cur:.2f}% | {share_py:.2f}% | {share_cur - share_py:+.2f} pp |",
        f"| Imports from Japan (USD) | {fmt_usd(jm_cur)} | {fmt_usd(jm_py)} | {fmt_pct(pct(jm_cur, jm_py))} |",
        f"| Trade balance (USD) | {fmt_usd(ytd_cur - jm_cur)} | {fmt_usd(ytd_py - jm_py)} | |",
        "",
        "## Top 5 products (YTD)",
        "| Product (HS4) | USD | Growth |",
        "|---|---|---|",
        *[f"| {r['name']} | {fmt_usd(r['cur'])} | {fmt_pct(r['growth'])} |" for _, r in top.iterrows()],
        "",
        "## Biggest movers (YTD vs. last year)",
        *[f"- ▲ {r['name']}: +{fmt_usd(r['delta'])}" for _, r in gainers.iterrows()],
        *[f"- ▼ {r['name']}: {fmt_usd(r['delta'])}" for _, r in losers.iterrows()],
        "",
        "---",
        "*Source: Japan Customs (Ministry of Finance) via e-Stat, Trade Statistics by commodity and country (品別国別表), "
        "HS chapters 01–24. Values: Japan's imports (CIF) / exports (FOB), converted to USD with FRED monthly rates.*",
    ]
    if prelim:
        lines.append(f"*{y} figures are preliminary and subject to revision.*")

    os.makedirs(REPORTS, exist_ok=True)
    out = os.path.join(REPORTS, f"{last:%Y-%m}_Mexico_Japan_Note.md")
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"\nSaved: {out}")


if __name__ == "__main__":
    main()
