"""Riset: gerak harga BBRI di sekitar pembagian dividen (hanya baca data Yahoo)."""
import json, os
import pandas as pd, yfinance as yf

OUT = "hasil_dividen"; os.makedirs(OUT, exist_ok=True)
t = yf.Ticker("BBRI.JK")
h = t.history(start="2015-01-01", auto_adjust=False, actions=True)
h.index = h.index.tz_localize(None).normalize()
ih = yf.Ticker("^JKSE").history(start="2015-01-01", auto_adjust=False)
ih.index = ih.index.tz_localize(None).normalize()
div = h[h["Dividends"] > 0]["Dividends"]

def pct(a, b): return round((b / a - 1) * 100, 2)
idx = list(h.index)
hasil = []
for ex, d in div.items():
    i = idx.index(ex)
    if i < 21 or i + 10 >= len(idx): continue
    cum = idx[i - 1]; c = h["Close"]
    r = {"ex_date": str(ex.date()), "cum_date": str(cum.date()), "dividen": float(d),
         "dividen_pct": pct(c.iloc[i-1], c.iloc[i-1] + d),
         "naik_20h_ke_cum": pct(c.iloc[i-21], c.iloc[i-1]),
         "naik_10h_ke_cum": pct(c.iloc[i-11], c.iloc[i-1]),
         "naik_5h_ke_cum": pct(c.iloc[i-6], c.iloc[i-1]),
         "tertinggi_20h_vs_awal": pct(c.iloc[i-21], h["High"].iloc[i-21:i].max()),
         "ex_open_vs_cum": pct(c.iloc[i-1], h["Open"].iloc[i]),
         "ex_close_vs_cum": pct(c.iloc[i-1], c.iloc[i]),
         "ex_plus5_vs_cum": pct(c.iloc[i-1], c.iloc[i+5]),
         "ex_plus10_vs_cum": pct(c.iloc[i-1], c.iloc[i+10])}
    try:
        ic = ih["Close"]; j = ic.index.get_indexer([cum])[0]
        r["ihsg_20h_ke_cum"] = pct(ic.iloc[j-20], ic.iloc[j])
    except Exception: r["ihsg_20h_ke_cum"] = None
    hasil.append(r)

df = pd.DataFrame(hasil); df.to_csv(f"{OUT}/per_dividen.csv", index=False)
num = df.drop(columns=["ex_date", "cum_date"])
ring = {"jumlah_dividen": len(df), "rata2": num.mean().round(2).to_dict(),
        "median": num.median().round(2).to_dict(),
        "persen_naik_20h": round((df["naik_20h_ke_cum"] > 0).mean() * 100, 1),
        "persen_tertinggi_20h_capai_3pct": round((df["tertinggi_20h_vs_awal"] >= 3).mean() * 100, 1)}
json.dump(ring, open(f"{OUT}/ringkasan.json", "w"), indent=1)
seg = h.loc["2025-11-17":"2026-01-30", ["Open", "High", "Low", "Close", "Volume", "Dividends"]].copy()
seg["IHSG"] = ih["Close"].reindex(seg.index)
seg.round(2).to_csv(f"{OUT}/harian_des2025.csv")
print(df.to_string()); print(json.dumps(ring, indent=1))
