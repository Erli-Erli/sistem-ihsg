"""Analisis pola 30 menit pertama IHSG dan saham LQ45 (alat riset, bukan rekomendasi).

Pertanyaan:
 1. Apakah arah 30 menit pertama (09.00-09.30) meramalkan arah sisa hari (09.30-tutup)?
 2. Seberapa sering titik tertinggi/terendah harian terjadi di 30 menit pertama?
 3. Bagaimana saham bergerak setelah dibuka gap naik / gap turun (data harian 3 tahun)?
 4. Mana lebih baik: beli di harga buka 09.00 atau beli 09.30 (tahan sampai tutup, atau TP +3% / SL -2%)?
 5. Uji ketahanan dengan data 1 jam (2 tahun): jam pertama vs sisa hari.
Margin error: bootstrap per TANGGAL (saham bergerak bersamaan di hari yang sama).
"""
import csv, json, os, time
import numpy as np
import pandas as pd
import yfinance as yf

OUT = "hasil_30menit"
os.makedirs(OUT, exist_ok=True)
RNG = np.random.default_rng(42)
TZ = "Asia/Jakarta"

kode = [r["kode"] for r in csv.DictReader(open("config/emiten.csv", encoding="utf-8")) if r["lq45"] == "true"]
TICK = ["^JKSE"] + [k + ".JK" for k in kode]


def unduh(t, interval, period):
    for i in range(3):
        try:
            d = yf.download(t, interval=interval, period=period, progress=False, auto_adjust=False, threads=False)
            if isinstance(d.columns, pd.MultiIndex):
                d.columns = d.columns.get_level_values(0)
            d = d.dropna(subset=["Open", "High", "Low", "Close"])
            if interval != "1d":
                idx = d.index if d.index.tz is not None else d.index.tz_localize("UTC")
                d.index = idx.tz_convert(TZ)
            else:
                d.index = pd.to_datetime(d.index).tz_localize(None).normalize()
            return d
        except Exception as e:
            print("ulang", t, interval, e)
            time.sleep(3)
    return pd.DataFrame()


def boot_mean(df, col, n=2000):
    """rata-rata col dengan CI 95% bootstrap per tanggal"""
    g = df.groupby("tanggal")[col].agg(["sum", "count"])
    s, c = g["sum"].to_numpy(), g["count"].to_numpy()
    if len(s) < 5:
        return {"nilai": float(s.sum() / c.sum()) if c.sum() else None, "ci": None, "n": int(c.sum()), "hari": len(s)}
    idx = RNG.integers(0, len(s), size=(n, len(s)))
    b = s[idx].sum(1) / c[idx].sum(1)
    return {"nilai": float(s.sum() / c.sum()), "ci": [float(np.percentile(b, 2.5)), float(np.percentile(b, 97.5))],
            "n": int(c.sum()), "hari": int(len(s))}


rows, rows_h, rows_d = [], [], []
for t in TICK:
    dd = unduh(t, "1d", "3y")
    if dd.empty:
        print("lewati", t); continue
    dd["prev"] = dd["Close"].shift(1)
    nama = t.replace(".JK", "").replace("^JKSE", "IHSG")
    # --- harian 3 tahun: gap ---
    x = dd.dropna(subset=["prev"]).copy()
    for tgl, r in x.iterrows():
        if r["prev"] <= 0 or r["Open"] <= 0:
            continue
        rows_d.append({"kode": nama, "tanggal": tgl.date().isoformat(), "gap": r["Open"] / r["prev"] - 1,
                       "oc": r["Close"] / r["Open"] - 1,
                       "isi_naik": float(r["Low"] <= r["prev"]), "isi_turun": float(r["High"] >= r["prev"])})
    # --- 5 menit 60 hari ---
    m5 = unduh(t, "5m", "60d")
    time.sleep(0.5)
    for tgl, g in (m5.groupby(m5.index.date) if not m5.empty else []):
        g = g.sort_index()
        tm = g.index.time
        first = g[(g.index.hour == 9) & (g.index.minute < 5)]
        if first.empty:
            continue
        k = pd.Timestamp(tgl)
        if k not in dd.index:
            continue
        d = dd.loc[k]
        if not np.isfinite(d["prev"]) or d["prev"] <= 0:
            continue
        O = float(first["Open"].iloc[0])
        w30 = g[(g.index.hour == 9) & (g.index.minute < 30)]
        sesudah = g[(g.index.hour > 9) | ((g.index.hour == 9) & (g.index.minute >= 30))]
        if len(w30) < 4 or sesudah.empty:
            continue
        P30 = float(w30["Close"].iloc[-1])
        H30, L30 = float(w30["High"].max()), float(w30["Low"].min())
        C, H, L = float(d["Close"]), float(d["High"]), float(d["Low"])
        rec = {"kode": nama, "tanggal": tgl.isoformat(), "gap": O / d["prev"] - 1, "r30": P30 / O - 1,
               "sisa": C / P30 - 1, "oc": C / O - 1,
               "tinggi_di30": float(H30 >= H * 0.999), "rendah_di30": float(L30 <= L * 1.001),
               "rentang30_vs_hari": (H30 - L30) / (H - L) if H > L else np.nan}
        # tembus rentang pembukaan (opening range) setelah 09.30
        arah = 0
        for _, b in sesudah.iterrows():
            if b["High"] > H30 and b["Low"] < L30:
                arah = 9; break
            if b["High"] > H30:
                arah = 1; break
            if b["Low"] < L30:
                arah = -1; break
        rec["tembus"] = arah
        rec["tutup_vs_tembus"] = (C / H30 - 1) if arah == 1 else ((C / L30 - 1) if arah == -1 else np.nan)

        # simulasi TP +3% / SL -2% sampai tutup
        def sim(entry, bars):
            tp, sl = entry * 1.03, entry * 0.98
            for _, b in bars.iterrows():
                if b["Low"] <= sl:
                    return -0.02, "sl"
                if b["High"] >= tp:
                    return 0.03, "tp"
            return C / entry - 1, "tutup"
        if nama != "IHSG":
            rec["sim_buka"], rec["hasil_buka"] = sim(O, g)
            rec["sim_930"], rec["hasil_930"] = sim(P30, sesudah)
        rows.append(rec)
    # --- 1 jam 2 tahun ---
    h1 = unduh(t, "1h", "730d")
    time.sleep(0.5)
    for tgl, g in (h1.groupby(h1.index.date) if not h1.empty else []):
        g = g.sort_index()
        b9 = g[g.index.hour == 9]
        k = pd.Timestamp(tgl)
        if b9.empty or k not in dd.index or len(g) < 3:
            continue
        O = float(b9["Open"].iloc[0]); P = float(b9["Close"].iloc[0]); C = float(dd.loc[k, "Close"])
        if O <= 0 or P <= 0:
            continue
        rows_h.append({"kode": nama, "tanggal": tgl.isoformat(), "r1j": P / O - 1, "sisa": C / P - 1})
    print("ok", nama, len(rows), len(rows_h), len(rows_d))

df, dh, dg = pd.DataFrame(rows), pd.DataFrame(rows_h), pd.DataFrame(rows_d)
df.to_csv(f"{OUT}/data_5m.csv", index=False); dh.to_csv(f"{OUT}/data_1j.csv", index=False)
H = {"periode_5m": [df["tanggal"].min(), df["tanggal"].max()] if len(df) else None,
     "periode_1j": [dh["tanggal"].min(), dh["tanggal"].max()] if len(dh) else None,
     "periode_harian": [dg["tanggal"].min(), dg["tanggal"].max()] if len(dg) else None}


def lanjut(d, a, b, ambang=0.0):
    x = d[(d[a].abs() > ambang) & (d[b] != 0)].copy()
    x["lanjut"] = (np.sign(x[a]) == np.sign(x[b])).astype(float)
    return boot_mean(x, "lanjut")


for nama_grup, sub in [("IHSG", df[df.kode == "IHSG"]), ("SAHAM_LQ45", df[df.kode != "IHSG"])]:
    if sub.empty:
        continue
    r = {}
    r["lanjut_arah_30mnt"] = lanjut(sub, "r30", "sisa")
    r["lanjut_arah_30mnt_gerak_besar"] = lanjut(sub, "r30", "sisa", 0.005 if nama_grup == "IHSG" else 0.01)
    r["korelasi_r30_sisa"] = float(sub[["r30", "sisa"]].corr().iloc[0, 1])
    r["tinggi_harian_di_30mnt"] = boot_mean(sub, "tinggi_di30")
    r["rendah_harian_di_30mnt"] = boot_mean(sub, "rendah_di30")
    r["porsi_rentang_harian_di_30mnt"] = float(sub["rentang30_vs_hari"].median())
    for nm, cond in [("naik_30mnt", sub["r30"] > 0), ("turun_30mnt", sub["r30"] < 0)]:
        r[f"sisa_hari_bila_{nm}"] = boot_mean(sub[cond], "sisa")
    t1 = sub[sub.tembus == 1]; t2 = sub[sub.tembus == -1]
    r["tembus_atas_dulu_pct"] = float((sub.tembus == 1).mean()); r["tembus_bawah_dulu_pct"] = float((sub.tembus == -1).mean())
    r["tidak_tembus_pct"] = float((sub.tembus == 0).mean())
    if len(t1): r["tutup_di_atas_batas_atas_bila_tembus_atas"] = boot_mean(t1.assign(z=(t1.tutup_vs_tembus > 0).astype(float)), "z")
    if len(t2): r["tutup_di_bawah_batas_bawah_bila_tembus_bawah"] = boot_mean(t2.assign(z=(t2.tutup_vs_tembus < 0).astype(float)), "z")
    for nm, lo, hi in [("gap_turun_lebih_1", -9, -0.01), ("gap_turun_0_1", -0.01, 0), ("gap_naik_0_1", 0, 0.01), ("gap_naik_lebih_1", 0.01, 9)]:
        s2 = sub[(sub.gap > lo) & (sub.gap <= hi)]
        if len(s2):
            r[f"{nm}"] = {"buka_ke_tutup": boot_mean(s2, "oc"), "r30": boot_mean(s2, "r30"), "sisa": boot_mean(s2, "sisa")}
    if nama_grup != "IHSG":
        for nm in ["buka", "930"]:
            r[f"strategi_beli_{nm}"] = {"rata2": boot_mean(sub, f"sim_{nm}"),
                                       "tp_pct": float((sub[f"hasil_{nm}"] == "tp").mean()),
                                       "sl_pct": float((sub[f"hasil_{nm}"] == "sl").mean())}
        s3 = sub[sub.r30 < 0]
        r["strategi_beli_930_hanya_bila_30mnt_turun"] = {"rata2": boot_mean(s3, "sim_930"), "n": len(s3)}
        s4 = sub[sub.r30 > 0]
        r["strategi_beli_930_hanya_bila_30mnt_naik"] = {"rata2": boot_mean(s4, "sim_930"), "n": len(s4)}
    H[nama_grup] = r

for nama_grup, sub in [("IHSG_1jam", dh[dh.kode == "IHSG"]), ("SAHAM_1jam", dh[dh.kode != "IHSG"])]:
    if len(sub):
        H[nama_grup] = {"lanjut_arah_jam1": lanjut(sub, "r1j", "sisa"), "korelasi": float(sub[["r1j", "sisa"]].corr().iloc[0, 1]),
                        "sisa_bila_jam1_naik": boot_mean(sub[sub.r1j > 0], "sisa"), "sisa_bila_jam1_turun": boot_mean(sub[sub.r1j < 0], "sisa")}

for nama_grup, sub in [("IHSG_harian", dg[dg.kode == "IHSG"]), ("SAHAM_harian", dg[dg.kode != "IHSG"])]:
    r = {"semua_hari_buka_ke_tutup": boot_mean(sub, "oc")}
    for nm, lo, hi in [("gap_turun_lebih_2", -9, -0.02), ("gap_turun_1_2", -0.02, -0.01), ("gap_turun_0_1", -0.01, 0),
                       ("gap_naik_0_1", 0, 0.01), ("gap_naik_1_2", 0.01, 0.02), ("gap_naik_lebih_2", 0.02, 9)]:
        s2 = sub[(sub.gap > lo) & (sub.gap <= hi)]
        if len(s2):
            r[nm] = {"buka_ke_tutup": boot_mean(s2, "oc"),
                     "tutup_hijau_dari_buka": boot_mean(s2.assign(z=(s2.oc > 0).astype(float)), "z"),
                     "gap_terisi": boot_mean(s2, "isi_naik" if lo >= 0 else "isi_turun")}
    H[nama_grup] = r

json.dump(H, open(f"{OUT}/ringkasan.json", "w"), indent=1, default=str)
print(json.dumps(H, indent=1, default=str)[:4000])
