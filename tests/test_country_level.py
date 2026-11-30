"""Checks for the v4.0 country-level products and display layers.

Covers: exact-name matching used for map outlines (display_match.py), the monthly
national series (same aggregation rules as the annual national panel), the
mean-versus-total file and its worked examples, and the world-map data for
provinces without an outline.
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
DATA = ROOT / "build" / "site" / "data" / "v2"
GEO = ROOT / "build" / "site" / "data" / "geo"
built = pytest.mark.skipif(not (DATA / "adm0" / "ntl_adm0_monthly.parquet").exists(), reason="v4 build not present")


# ---------------------------------------------------------------- display_match
def test_norm_and_wildcard():
    from display_match import norm, pattern
    assert norm("Haute-Savoie") == "hautesavoie"
    assert norm("Bærum") == norm("Baerum") == "baerum"
    assert norm("Bodø") == "bodoe" and norm("Ås") == "aas"
    assert pattern("B�rum").fullmatch(norm("Baerum"))
    assert pattern("Bod�").fullmatch(norm("Bodoe"))
    assert not pattern("Savoie").fullmatch(norm("Haute-Savoie"))
    assert not pattern("B�rum").fullmatch(norm("Bergen"))


def test_exact_matches_unique_and_unused():
    from display_match import exact_matches
    wb2 = pd.DataFrame({"ISO_A3": ["FRA", "FRA", "FRA", "NOR", "NOR"],
                        "ADM2CD_c": ["F1", "F2", "F3", "N1", "N2"],
                        "NAM_2": ["Haute-Savoie", "Savoie", "Ain", "B�rum", "Nes"]})
    xw = pd.DataFrame({"ISO_A3": ["FRA", "FRA", "FRA", "NOR", "NOR", "NOR"],
                       "ADM2CD_c": ["s1", "s2", "s3", "s4", "s5", "s6"],
                       "NAM_2": ["Haute-Savoie", "Savoie", "Ain", "Baerum", "Nes", "Nes"],
                       "geom_ref": ["", "", "ADM2:F3", "", "", ""]})
    m = exact_matches(xw, wb2)
    assert m.to_dict() == {"s1": "F1", "s2": "F2", "s4": "N1"}   # Ain already used; two 'Nes' -> ambiguous, dropped


# ---------------------------------------------------------------- national monthly
@built
def test_monthly_keys_and_span():
    m = pd.read_parquet(DATA / "adm0" / "ntl_adm0_monthly.parquet")
    assert not m.duplicated(["iso3", "date"]).any()
    assert m.date.min() == "2012-01" and m.groupby("iso3").size().max() == 168
    assert "TWN" in set(m.iso3)
    d = pd.read_csv(DATA / "adm0" / "ntl_adm0_monthly_dictionary.csv")
    assert list(d.column) == list(m.columns)


@built
def test_national_rule_reproduces_annual_panel():
    from build_country_level import national
    a = pd.read_parquet(DATA / "adm1_wb" / "adm1_wb_annual_global.parquet")
    mine = national(a, ["year"]).set_index(["iso3", "year"]).sort_index()
    pub = pd.read_parquet(DATA / "adm0" / "ntl_adm0_annual_econ.parquet").set_index(["iso3", "year"]).sort_index()
    assert mine.index.equals(pub.index)
    for c in ["ntl_sum", "ntl_nogf_5km_sum", "ntl_mean", "w_valid", "coverage", "n_adm1", "n_adm1_missing", "n_adm1_without_pixels"]:
        np.testing.assert_allclose(mine[c].astype(float), pub[c].astype(float), rtol=1e-9, equal_nan=True, err_msg=c)


@built
def test_monthly_equals_sum_of_adm1_rows():
    m = pd.read_parquet(DATA / "adm0" / "ntl_adm0_monthly.parquet").set_index(["iso3", "date"])
    for iso in ["DZA", "IDN", "NOR", "BRA"]:
        p = pd.read_parquet(DATA / "adm1_wb" / "monthly" / f"{iso}.parquet")
        g = p.groupby("date")
        missing = (p.ntl_sum.isna() & (p.w_total.fillna(0) > 0)).groupby(p.date).any()
        s = g.ntl_sum.sum(min_count=1)
        for date in s.index:
            v = m.loc[(iso, date), "ntl_sum"]
            if missing[date]:
                assert np.isnan(v), (iso, date)
            else:
                assert v == pytest.approx(s[date], rel=1e-9), (iso, date)
        np.testing.assert_allclose(m.loc[iso].ntl_mean, m.loc[iso].ntl_sum / m.loc[iso].w_valid, rtol=1e-9)


# ---------------------------------------------------------------- mean versus total
@built
def test_mean_total_identity_and_examples():
    mt = json.loads((DATA / "analysis" / "mean_total.json").read_text(encoding="utf-8"))
    a1 = json.loads((DATA / "analysis" / "adm1_annual.json").read_text(encoding="utf-8"))
    assert mt["years"] == a1["years"] and set(mt["units"]) == set(a1["units"])
    a = pd.read_parquet(DATA / "adm1_wb" / "adm1_wb_annual_global.parquet")
    # identity in the published file, where the mean's fixed-decimal rounding cannot dominate
    # (very dark units: the published mean is rounded to 6 decimals and can read 0; see VALIDATION_REPORT A12)
    ok = a.ntl_sum.notna() & a.ntl_mean.notna() & (a.w_valid > 0)
    gap = (a.ntl_sum - a.ntl_mean * a.w_valid).abs()[ok]
    bound = (0.5e-4 + 0.5e-6 * a.w_valid + 0.5e-3 * a.ntl_mean.abs() + 1e-6 * a.ntl_sum.abs())[ok]   # sum 4, mean 6, w_valid 3 decimals; float32 source
    assert (gap <= bound).all(), (gap / bound).max()
    k = mt["years"].index(2023)
    w = a[a.year == 2023].set_index("ADM1CD_c").w_valid
    got = pd.Series({c: u["wv"][k] for c, u in mt["units"].items()}).reindex(w.index)
    np.testing.assert_allclose(got.astype(float), w, rtol=1e-6, equal_nan=True)   # the JSON copy of w_valid
    y = a[(a.year == 2023) & (a.ISO_A3 == "ARE")].set_index("ADM1CD_c")
    ex = mt["examples"]["ARE"]["years"]["2023"]
    assert ex["abu_dhabi_sum_share"] == pytest.approx(y.ntl_sum["ARE001"] / y.ntl_sum.sum(), abs=1e-4)
    assert ex["abu_dhabi_mean_rank"] == 7 and ex["abu_dhabi_sum_rank"] == 1
    i = a[(a.year == 2023) & (a.ISO_A3 == "IDN")].set_index("ADM1CD_c")
    java = ["IDN011", "IDN012", "IDN013", "IDN014", "IDN015", "IDN016"]
    assert set(i.loc[java].NAM_1.str.contains("Jakarta|Jawa|Yogyakarta|Banten")) == {True}
    ex = mt["examples"]["IDN"]["years"]["2023"]
    assert ex["java_sum_share"] == pytest.approx(i.ntl_sum[java].sum() / i.ntl_sum.sum(), abs=1e-4)


# ---------------------------------------------------------------- world map
@built
def test_world_map_covers_every_unit_once():
    v = json.loads((GEO / "world_adm1_values.json").read_text(encoding="utf-8"))
    drawn = set(v["units"])
    undrawn = {u["code"] for g in v["unmapped"].values() for u in g["units"]}
    assert not drawn & undrawn
    allc = set(pd.read_parquet(DATA / "adm1_wb" / "adm1_wb_annual_global.parquet", columns=["ADM1CD_c"]).ADM1CD_c)
    assert drawn | undrawn == allc
    geo = json.loads((GEO / "world_adm1.geojson").read_text(encoding="utf-8"))
    assert {f["properties"]["code"] for f in geo["features"]} == drawn
    fra = {u["code"] for u in v["unmapped"].get("FRA", {"units": []})["units"]}
    assert fra <= {"FRA001"}   # only Clipperton Island left without an outline


@built
def test_unmapped_group_mean_is_exact():
    v = json.loads((GEO / "world_adm1_values.json").read_text(encoding="utf-8"))
    a = pd.read_parquet(DATA / "adm1_wb" / "adm1_wb_annual_global.parquet")
    g = v["unmapped"]["NOR"]
    k = v["years"].index(2023)
    s = a[(a.year == 2023) & a.ADM1CD_c.isin([u["code"] for u in g["units"]])]
    assert g["mean"][k] == pytest.approx(s.ntl_sum.sum() / s.w_valid.sum(), rel=1e-3)
