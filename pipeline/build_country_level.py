"""Country-level (ADM0) products and the 'mean versus total' data (v4.0).

Run after build_analysis.py (and build_world_map.py). Reads only files this project
already publishes; nothing is modelled or interpolated.

Writes
  data/v2/adm0/ntl_adm0_monthly.{csv,parquet} (+ _dictionary.csv)
      National monthly lights: exact sums of the World Bank ADM1 monthly rows, with the
      same rules as the annual national panel (ntl_adm0_annual_econ): Taiwan split from
      the source's China unit 'Taiwan Sheng'; units without any pixel are counted but
      ignored; if any unit with pixels has no valid observation, the national sums are NA.
  data/v2/analysis/mean_total.json
      Valid and total pixel weights per ADM1 unit and year (joins adm1_annual.json), and
      the worked examples (UAE, Indonesia) computed from the data for every year.
  data/v2/analysis/country_outlines.json
      Per economy: number of ADM1 units and how many have a map outline.
  data/v2/crosswalks/geo_match_wb_adm1{.csv,_summary.json}
      Copies of the map-outline audit written by build_adm1_from_districts.py.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "build" / "site"
DATA = SITE / "data" / "v2"
REL = ROOT / "build" / "release"
OUT = DATA / "analysis"

# The six provinces on the island of Java (codes and source names checked below)
JAVA = {"IDN011": "DKI Jakarta", "IDN012": "Jawa Barat", "IDN013": "Jawa Tengah",
        "IDN014": "Daerah Istimewa Yogyakarta", "IDN015": "Jawa Timur", "IDN016": "Banten"}
UAE = {"ARE001": "Abu Dhabi", "ARE003": "Dubai"}

ADM0_MONTHLY_DICT = {
    "iso3": "ISO 3166 alpha-3 code of the economy (source ISO_A3; TWN split from the source's CHN unit 'Taiwan Sheng')",
    "country": "Name as in the source (most frequent NAM_0 of the code); 'Taiwan' for TWN",
    "date": "Month, YYYY-MM",
    "year": "Year",
    "month": "Month (1-12)",
    "n_adm1": "Number of World Bank ADM1 units aggregated",
    "n_adm1_missing": "ADM1 units with pixels but no valid observation this month; if > 0 the national sums are NA",
    "n_adm1_without_pixels": "ADM1 units that contain no pixel (w_total = 0); contribute nothing",
    "n_adm2_no_valid_data": "Districts without a valid observation this month (their light is missing from the sums)",
    "ntl_sum": "Sum of radiance over valid pixels, nW·cm⁻²·sr⁻¹ × px (exact sum of ADM1 monthly sums); a lower bound when n_adm2_no_valid_data > 0",
    "ntl_nogf_5km_sum": "As ntl_sum, excluding 5 km buffers around gas-flaring sites",
    "ntl_mean": "Coverage-weighted mean radiance, nW·cm⁻²·sr⁻¹ = ntl_sum / w_valid (exact)",
    "w_valid": "Sum of valid-pixel coverage weights",
    "w_total": "Sum of all pixel coverage weights",
    "coverage": "w_valid / w_total (low in cloudy months and in high-latitude summers)",
    "w_valid_estimated_share": "Share of w_valid that was estimated (dark districts; see methods)",
}


def national(a: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    """Exact national aggregation of World Bank ADM1 rows (same rules as the annual panel)."""
    a = a.copy()
    a["iso3"] = np.where((a.ISO_A3 == "CHN") & (a.NAM_1 == "Taiwan Sheng"), "TWN", a.ISO_A3)
    a["country"] = np.where(a.iso3 == "TWN", "Taiwan", a.NAM_0)
    a["_est_w"] = a.w_valid_estimated_share.fillna(0) * a.w_valid
    a["_nopix"] = a.ntl_sum.isna() & (a.w_total.fillna(0) == 0)
    a["_miss"] = a.ntl_sum.isna() & ~a._nopix
    g = a.groupby(["iso3", *keys])
    cols = ["ntl_sum", "ntl_nogf_5km_sum", "w_valid", "w_total", "_est_w"] + (["n_adm2_no_valid_data"] if "n_adm2_no_valid_data" in a else [])
    d = pd.concat([g.size().rename("n_adm1"), g._miss.sum().astype(int).rename("n_adm1_missing"),
                   g._nopix.sum().astype(int).rename("n_adm1_without_pixels"), g[cols].sum(min_count=1)], axis=1).reset_index()
    name = a.groupby("iso3").country.agg(lambda x: x.value_counts().index[0]).rename("country")
    d = d.merge(name, on="iso3", how="left")
    d.loc[d.n_adm1_missing > 0, ["ntl_sum", "ntl_nogf_5km_sum"]] = np.nan
    d["ntl_mean"] = (d.ntl_sum / d.w_valid).where(d.w_valid > 0)
    d["coverage"] = d.w_valid / d.w_total
    d["w_valid_estimated_share"] = (d._est_w / d.w_valid).where(d.w_valid > 0)
    return d.drop(columns="_est_w")


def adm0_monthly():
    src = REL / "adm1_wb_monthly_global.parquet"
    if src.exists():
        m = pd.read_parquet(src)
    else:   # the per-country files on the site hold the same rows
        m = pd.concat([pd.read_parquet(p) for p in sorted((DATA / "adm1_wb" / "monthly").glob("*.parquet"))], ignore_index=True)
    d = national(m, ["date", "year", "month"])
    d["n_adm2_no_valid_data"] = d.n_adm2_no_valid_data.fillna(0).astype(int)
    d = d[list(ADM0_MONTHLY_DICT)].sort_values(["iso3", "date"]).reset_index(drop=True)
    out = DATA / "adm0"
    d.to_parquet(out / "ntl_adm0_monthly.parquet", index=False)
    d.to_csv(out / "ntl_adm0_monthly.csv", index=False, encoding="utf-8", float_format="%.6g")
    pd.DataFrame({"column": list(ADM0_MONTHLY_DICT), "description": list(ADM0_MONTHLY_DICT.values())}) \
        .to_csv(out / "ntl_adm0_monthly_dictionary.csv", index=False, encoding="utf-8")
    return d, m


def rnd(v, n=5):
    return None if v is None or not np.isfinite(v) else float(f"{v:.{n}g}")


def examples(a: pd.DataFrame, years: list[int]) -> dict:
    """UAE and Indonesia facts for every year, computed from adm1_wb_annual."""
    names = a.drop_duplicates("ADM1CD_c").set_index("ADM1CD_c").NAM_1
    for code, nm in {**JAVA, **UAE}.items():
        assert names.get(code) == nm, (code, names.get(code), nm)
    out = {"ARE": {"units": UAE, "years": {}}, "IDN": {"units": JAVA, "years": {}}}
    for y in years:
        d = a[a.year == y].set_index("ADM1CD_c")
        u = d[d.ISO_A3 == "ARE"]
        if u.ntl_sum.notna().all() and len(u):
            out["ARE"]["years"][y] = {
                "n_units": int(len(u)),
                "abu_dhabi_mean": rnd(u.at["ARE001", "ntl_mean"]), "dubai_mean": rnd(u.at["ARE003", "ntl_mean"]),
                "abu_dhabi_mean_rank": int(u.ntl_mean.rank(ascending=False, method="min")["ARE001"]),
                "abu_dhabi_sum_rank": int(u.ntl_sum.rank(ascending=False, method="min")["ARE001"]),
                "abu_dhabi_sum_share": rnd(u.at["ARE001", "ntl_sum"] / u.ntl_sum.sum(), 4),
                "abu_dhabi_pixel_share": rnd(u.at["ARE001", "w_valid"] / u.w_valid.sum(), 4),
                "dubai_sum_share": rnd(u.at["ARE003", "ntl_sum"] / u.ntl_sum.sum(), 4),
                "dubai_pixel_share": rnd(u.at["ARE003", "w_valid"] / u.w_valid.sum(), 4)}
        i = d[d.ISO_A3 == "IDN"]
        if i.ntl_sum.notna().all() and len(i):
            j = i.index.isin(list(JAVA))
            rank = i.ntl_mean.rank(ascending=False, method="min")
            java_mean = i.ntl_sum[j].sum() / i.w_valid[j].sum()
            rest_mean = i.ntl_sum[~j].sum() / i.w_valid[~j].sum()
            out["IDN"]["years"][y] = {
                "n_units": int(len(i)), "java_sum_share": rnd(i.ntl_sum[j].sum() / i.ntl_sum.sum(), 4),
                "java_pixel_share": rnd(i.w_valid[j].sum() / i.w_valid.sum(), 4),
                "java_mean": rnd(java_mean), "rest_mean": rnd(rest_mean), "java_to_rest_mean_ratio": rnd(java_mean / rest_mean, 4),
                "java_mean_ranks": sorted(int(x) for x in rank[j]),
                "java_are_top6_by_mean": bool(sorted(int(x) for x in rank[j]) == [1, 2, 3, 4, 5, 6])}
    for k in out:
        ys = out[k]["years"]
        if k == "ARE":
            out[k]["summary"] = {"years": len(ys), "abu_dhabi_lowest_mean_years": [y for y, v in ys.items() if v["abu_dhabi_mean_rank"] == v["n_units"]],
                                 "abu_dhabi_largest_sum_years": [y for y, v in ys.items() if v["abu_dhabi_sum_rank"] == 1]}
        else:
            out[k]["summary"] = {"years": len(ys), "java_top6_by_mean_years": [y for y, v in ys.items() if v["java_are_top6_by_mean"]],
                                 "java_sum_share_range": [min(v["java_sum_share"] for v in ys.values()), max(v["java_sum_share"] for v in ys.values())]}
    return out


def main():
    d, m = adm0_monthly()
    # the monthly national sums equal the sums of the ADM1 rows where nothing is missing
    a = pd.read_parquet(DATA / "adm1_wb" / "adm1_wb_annual_global.parquet")
    years = sorted(int(y) for y in a.year.unique())
    units = {}
    for code, g in a.groupby("ADM1CD_c", sort=True):
        g = g.set_index("year").reindex(years)
        units[code] = {"wv": [rnd(v, 7) for v in g.w_valid], "wt": [rnd(v, 7) for v in g.w_total]}
    mt = {"source": "adm1_wb_annual_global.parquet: w_valid and w_total per World Bank ADM1 unit (join on code with adm1_annual.json)",
          "identity": "ntl_sum = ntl_mean x w_valid for every unit-year (the source mean is the coverage-weighted mean)",
          "years": years, "units": units, "examples": examples(a, years)}
    (OUT / "mean_total.json").write_text(json.dumps(mt, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")

    # the published outline audit follows the outlines drawn (build_adm1_from_districts.py)
    import shutil
    for f in ("geo_match_wb_adm1.csv", "geo_match_wb_adm1_summary.json"):
        shutil.copy(ROOT / "build" / "crosswalks" / f, DATA / "crosswalks" / f)
    gm = pd.read_csv(ROOT / "build" / "crosswalks" / "geo_match_wb_adm1.csv", dtype=str, keep_default_na=False)
    gm["outlined"] = ~gm.map_status.str.startswith("unmapped")
    gm["iso3"] = gm.ISO_A3
    co = {iso: {"n_adm1": int(len(g)), "n_outlined": int(g.outlined.sum())} for iso, g in gm.groupby("iso3")}
    (OUT / "country_outlines.json").write_text(json.dumps(co, separators=(",", ":")), encoding="utf-8")

    ex = mt["examples"]
    print(f"adm0 monthly: {len(d):,} rows, {d.iso3.nunique()} economies, {d.date.min()}–{d.date.max()}, "
          f"national sums NA in {int(d.ntl_sum.isna().sum()):,} economy-months")
    print("ARE:", json.dumps(ex["ARE"]["summary"]), json.dumps(ex["ARE"]["years"][years[-2]]))
    print("IDN:", json.dumps(ex["IDN"]["summary"]), json.dumps(ex["IDN"]["years"][years[-2]]))


if __name__ == "__main__":
    main()
