"""Browser checks for v4.0: Countries page and Economic Analysis module D (mean versus total).
Serve build/site first:  python -m http.server 8766 --directory build/site
Run from this folder:    python check_countries.py"""
import os
import time

os.makedirs("shots", exist_ok=True)
from cdp import Browser

S = "http://localhost:8766/"
b = Browser(int(os.environ.get("NL_CDP_PORT", "9345"))); b.viewport(1440, 1000)
R = []
def check(name, cond, detail=""):
    R.append((name, bool(cond), detail)); print(("PASS " if cond else "FAIL ") + name, detail)

HOOK = "window.__dl=[];URL.createObjectURL=(o=>{window.__blob=o;return 'blob:x'});HTMLAnchorElement.prototype.click=function(){window.__dl.push(this.download)};1"

# ---------------- Countries page
b.goto(S + "countries.html", "document.querySelectorAll('#ctTable tbody tr').length>100", 40); time.sleep(1)
n = b.js("document.querySelectorAll('#ctTable tbody tr').length")
check("table lists every economy", n >= 230, n)
check("nav has Countries, marked current", b.js("document.querySelector('nav a[aria-current=page]').textContent.trim()") == "Countries")
first = b.js("document.querySelector('#ctTable tbody tr').dataset.iso")
check("default sort: total radiance, largest first", first in ("USA", "CHN", "RUS"), first)
b.js("[...document.querySelectorAll('[data-sort]')].find(x=>x.dataset.sort==='mean').click()"); time.sleep(0.3)
top = b.js("document.querySelector('#ctTable tbody tr').dataset.iso")
check("sort by mean puts a small bright economy first", top not in ("USA", "CHN", "RUS"), top)
b.js("[...document.querySelectorAll('[data-sort]')].find(x=>x.dataset.sort==='mean').click()"); time.sleep(0.3)
check("second click reverses the sort", b.js("document.querySelector('[aria-sort=ascending]') !== null"))
b.js("document.querySelector('#ctGroup [data-g=advanced]').click()"); time.sleep(0.3)
na = b.js("document.querySelectorAll('#ctTable tbody tr').length")
check("IMF filter: 41 advanced economies", na == 41, na)
b.js("document.querySelector('#ctGroup [data-g=all]').click()"); time.sleep(0.2)
b.js("{const f=document.getElementById('ctFind');f.value='indonesia';f.dispatchEvent(new Event('input'))}"); time.sleep(0.3)
check("search finds Indonesia", b.js("document.querySelectorAll('#ctTable tbody tr').length") == 1)
b.js("document.querySelector('#ctTable tbody tr').click()"); time.sleep(1)
check("row click opens the profile", "Indonesia" in b.js("document.getElementById('ctpName').textContent") and "#c=IDN" in b.js("location.href"))
check("profile charts drawn (total, mean, index with 3 series)",
      b.js("document.querySelectorAll('#ctp1 svg > path').length") >= 1 and b.js("document.querySelectorAll('#ctp3 svg > path').length") == 3)
check("profile links: explorer and mean vs total",
      "c=IDN" in b.js("document.getElementById('ctpExplore').href") and b.js("document.getElementById('ctpMT').href").endswith("#d=IDN"))
b.js("{const y=document.getElementById('ctYear');y.value='2015';y.dispatchEvent(new Event('change'))}"); time.sleep(0.4)
check("year change updates title", "2015" in b.js("document.getElementById('ctTitle').textContent"))
b.js("{const f=document.getElementById('ctFind');f.value='';f.dispatchEvent(new Event('input'))}"); time.sleep(0.3)
b.js(HOOK)
b.js("document.getElementById('ctExport').click()"); time.sleep(0.6)
txt = b.js("window.__blob ? window.__blob.text() : ''")
check("CSV export: one row per listed economy", b.js("window.__dl[0]") == "countries_2015.csv" and txt.count("\n") >= n, (b.js("window.__dl"), txt.count("\n")))
check("download links for annual and monthly national files", b.js("[...document.querySelectorAll('a[download]')].some(a=>a.href.endsWith('ntl_adm0_monthly.csv'))"))
b.goto("about:blank"); b.goto(S + "countries.html#c=NOR", "document.getElementById('ctpName').textContent.includes('Norway')", 30); time.sleep(0.6)
check("deep link #c=NOR opens Norway; outlined count shown",
      "(" in b.js("[...document.querySelectorAll('#ctTable tbody tr')].find(r=>r.dataset.iso==='NOR').textContent"))
b.shot("shots/v4_countries.png", full=False)
errs = b.errors(); check("no JS errors on Countries", not errs, errs[:3])

# ---------------- Module D
b.goto(S + "analysis.html#d=ARE", "document.querySelectorAll('#d1 .pts circle').length>0", 60); time.sleep(1.5)
check("module D: UAE default, 7 emirates plotted", b.js("document.querySelectorAll('#d1 .pts circle').length") == 7)
t = b.js("document.getElementById('dText').textContent")
check("UAE text from the data (lowest mean, largest total, 13 of 13 years)", "lowest" in t and "largest" in t and "13 of 13" in t, t[:160])
check("equal-total guides drawn", b.js("document.querySelectorAll('#d1 .guides line').length") >= 2)
rows = b.js("[...document.querySelectorAll('#d2 tbody tr')].map(r=>[...r.cells].map(c=>c.textContent))")
check("table: Abu Dhabi first by total, last by mean", rows[0][0] == "Abu Dhabi" and rows[0][1] == "1" and rows[0][2] == "7", rows[0])
b.js("document.querySelector('#dExample [data-x=IDN]').click()"); time.sleep(1)
t = b.js("document.getElementById('dText').textContent")
check("Indonesia example: Java share and mean ratio", "Java" in t and "×" in t and "of Indonesia's light" in t, t[:140])
check("Java provinces highlighted in table (6)", b.js("document.querySelectorAll('#d2 tbody tr.sel').length") == 6)
b.js("{const c=document.getElementById('dCountry');c.value='BRA';c.dispatchEvent(new Event('change'))}"); time.sleep(1)
t = b.js("document.getElementById('dText').textContent")
check("any country: generic summary with rank correlation", "Largest total" in t and "Rank correlation" in t, t[:120])
b.js("{const y=document.getElementById('dYear');y.value='2013';y.dispatchEvent(new Event('change'))}"); time.sleep(0.6)
check("year change updates the chart title", "2013" in b.js("document.getElementById('d1Title').textContent"))
b.js(HOOK)
b.js("document.querySelector('[data-export=d]').click()"); time.sleep(0.5)
check("module D CSV export", b.js("window.__dl[0]") == "BRA_2013_mean_vs_total.csv", b.js("window.__dl"))
b.js("{const y=document.getElementById('dYear');y.value='2023';y.dispatchEvent(new Event('change'))}"); time.sleep(0.3)
b.js("document.querySelector('#dExample [data-x=ARE]').click()"); time.sleep(0.8)
b.js("document.getElementById('mean-total').scrollIntoView()"); time.sleep(0.5)
b.shot("shots/v4_module_d.png", full=False)
b.js("document.querySelector('#dExample [data-x=IDN]').click()"); time.sleep(0.8)
b.shot("shots/v4_module_d_idn.png", full=False)
errs = b.errors(); check("no JS errors on analysis", not errs, errs[:3])

# ---------------- About: hypotheses
b.goto("about:blank"); b.goto(S + "about.html#hypotheses", "document.getElementById('hypotheses')", 30)
check("about: hypotheses table, marked proposed",
      b.js("document.querySelector('#hypotheses').nextElementSibling.nextElementSibling.querySelectorAll('tbody tr').length") >= 5
      and "not tested" in b.js("document.getElementById('hypotheses').textContent"))
b.close()
print(f"\n{sum(r[1] for r in R)}/{len(R)} passed")
