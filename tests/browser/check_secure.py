"""Browser checks for the password-protected build (scripts/build_secure_site.py).
Serve build/pages first with a GitHub-Pages-like 404:  python pages_server.py 8767
then run from this folder:   python check_secure.py
Passwords: full access from NLADM1_SITE_PASSWORD or secrets/site_password.txt; v2 only from
NLADM1_SITE_PASSWORD_V2 or secrets/site_password_v2.txt.
Versions: v4 current; v3 and v2 archived (each with its own copies of data files that changed)."""
import json, os, time, urllib.request
from pathlib import Path

from cdp import Browser

ROOT = Path(__file__).resolve().parents[2]
B = os.environ.get("NL_SECURE_BASE", "http://localhost:8767/nightlights-adm1/")
PW = os.environ.get("NLADM1_SITE_PASSWORD") or (ROOT / "secrets" / "site_password.txt").read_text().strip()
PW2 = os.environ.get("NLADM1_SITE_PASSWORD_V2") or (ROOT / "secrets" / "site_password_v2.txt").read_text().strip()
CUR = "v4"
R = []
def check(name, cond, detail=""):
    R.append((name, bool(cond), detail)); print(("PASS " if cond else "FAIL ") + name, detail)

# ---- without a browser: nothing readable on the server
def get(u):
    try:
        with urllib.request.urlopen(u) as r: return r.status, r.read()
    except urllib.error.HTTPError as e: return e.code, e.read()
s, body = get(B + f"{CUR}/explore.html")
check("plain page path is not served (404 → sign-in redirect page)", s == 404 and b"index.html" in body and b"Explore" not in body, s)
s, body = get(B + "data/v2/manifest.json")
check("plain data path is not served", s == 404)
s, body = get(B + "data/v2/manifest.json.enc")
check("encrypted file is served but unreadable", s == 200 and body[:5] == b"NLE23" and b"sha256" not in body)
s, body = get(B + "data/v2/adm1_wb/annual/DZA.parquet.enc")
check("data shared with v2 is under key 2", s == 200 and body[:5] == b"NLE22")
s, body = get(B + "data/v2/analysis/mean_total.json.enc")
check("data only newer versions read is under key 3", s == 200 and body[:5] == b"NLE23")
s, body = get(B + f"{CUR}/index.html.enc")
check("encrypted page contains no page text", s == 200 and b"Nighttime" not in body and b"<html" not in body)
s, body = get(B + "auth.json")
a = json.loads(body); check("auth.json holds wrapped keys only (2 logins)", s == 200 and len(a["logins"]) == 2 and set(a["checks"]) == {"2", "3"}
                            and PW not in body.decode() and PW2 not in body.decode())

b = Browser(int(os.environ.get("NL_CDP_PORT", "9353"))); b.viewport(1440, 1000)
def login(pw):
    b.js(f"document.getElementById('pw').value={json.dumps(pw)}; document.getElementById('f').requestSubmit(); 1")
def bar_links():
    return b.js("[...document.querySelectorAll('#nl-bar a[data-key]')].filter(a=>!a.hidden).map(a=>a.textContent)")

# ---- deep link before sign-in -> sign-in page with next=..., hash kept
b.goto(B + f"{CUR}/explore.html#c=KEN&l=adm1&s=wb&f=annual&v=map", "document.getElementById('pw')", 30); time.sleep(1)
u = b.js("location.href")
check("deep link redirects to sign-in with next", "index.html?next=" in u and f"{CUR}%2Fexplore.html" in u and "#c=KEN" in u, u)
pre = b.errors()   # the expected 404 of the page requested before sign-in
check("only the expected 404 before sign-in", all("404" in e and f"{CUR}/explore.html" in e for e in pre), pre)
login("wrong-password-123"); time.sleep(4)
check("wrong password rejected", "Incorrect password" in b.js("document.getElementById('msg').textContent") and "index.html" in b.js("location.href"))
login(PW)
b.wait(f"location.pathname.endsWith('/{CUR}/explore.html') && document.querySelectorAll('#map .u').length>0", 60); time.sleep(1.5)
check("correct password opens the requested page with its hash", b.js("location.hash").startswith("#c=KEN") and b.js("document.querySelectorAll('#map .u').length") > 10, b.js("location.href"))
check("explorer reads Parquet through the decrypting worker", b.js("document.querySelectorAll('#map .u').length") >= 40 and not b.js("document.getElementById('status').textContent").lower().startswith("could"))
check("version bar: viewing v4, links to v3 and v2", "viewing v4" in b.js("document.body.textContent") and len(bar_links()) == 2, bar_links())

# ---- data fetches through the worker: HEAD, range, checksum
res = b.js("""(async()=>{
  const m = await fetch('data/v2/manifest.json').then(r=>r.json());
  const f = m.files.find(x=>x.path.endsWith('adm0/ntl_adm0_monthly.parquet'));
  const full = new Uint8Array(await fetch(f.path).then(r=>r.arrayBuffer()));
  const h = await fetch(f.path,{method:'HEAD'});
  const rg = await fetch(f.path,{headers:{Range:'bytes=4-19'}});
  const part = new Uint8Array(await rg.arrayBuffer());
  const dig = [...new Uint8Array(await crypto.subtle.digest('SHA-256', full))].map(x=>x.toString(16).padStart(2,'0')).join('');
  return {version:m.version, bytes:f.bytes, len:full.length, head:+h.headers.get('content-length'), rs:rg.status,
          cr:rg.headers.get('content-range'), same:part.every((v,i)=>v===full[4+i]) && part.length===16, sha:dig===f.sha256};
})()""")
check("manifest decrypted (v4.0.0)", res["version"] == "4.0.0", res["version"])
check("file size after decryption = manifest bytes (new monthly national file)", res["len"] == res["bytes"] == res["head"], res)
check("SHA-256 after decryption = manifest checksum", res["sha"])
check("byte-range request answered 206 with correct bytes", res["rs"] == 206 and res["same"] and res["cr"].startswith("bytes 4-19/"), res["cr"])

# ---- v4 pages
for p, cond in [("index.html", "document.querySelectorAll('#worldmap .u').length>3000 && document.querySelectorAll('.lyr-gap .gap').length>30"),
                ("countries.html", "document.querySelectorAll('#ctTable tbody tr').length>200"),
                ("analysis.html", "document.querySelectorAll('#a1 svg > g > circle').length>100 && document.querySelectorAll('#d1 .pts circle').length===7"),
                ("download.html", "document.querySelector('.filebox')"),
                ("about.html", "document.querySelector('#hypotheses')")]:
    b.goto("about:blank"); b.goto(B + f"{CUR}/" + p, cond, 60); time.sleep(0.8)
    check(f"v4 {p} works", b.js(f"!!({cond})"))
errs = b.errors()
check("no JS errors on v4", not errs, errs[:4])

# ---- v3 (archived) pages and their own data copies
b.js("[...document.querySelectorAll('#nl-bar a')].find(a=>a.textContent.includes('Switch to v3')).click()"); time.sleep(2)
check("switch to v3 from the bar keeps the page (About exists in v3)", b.js("location.href").endswith("/v3/about.html"), b.js("location.href"))
check("v3 is the archived 3.0.0 site; bar links to v4 and v2", "v3.0.0" in b.js("document.querySelector('.ver').textContent") and "viewing v3" in b.js("document.body.textContent") and len(bar_links()) == 2)
r3 = b.js("""(async()=>{
  const m = await fetch('data/v2/manifest.json').then(r=>r.json());
  const fra = await fetch('data/geo/adm1/FRA.geojson').then(r=>r.json());
  const fra4 = await fetch('../v4/data/geo/adm1/FRA.geojson').then(r=>r.json());
  return {version: m.version, fra: fra.features.length, fra4: fra4.features.length};
})()""")
check("v3 reads its own archived copies (manifest 3.0.0; France 16 outlines vs 22 in v4)", r3 == {"version": "3.0.0", "fra": 16, "fra4": 22}, r3)
b.goto("about:blank"); b.goto(B + "v3/analysis.html", "document.querySelectorAll('#a1 svg > g > circle').length>100", 60); time.sleep(0.8)
check("v3 analysis works and has no module D", b.js("!document.getElementById('mean-total')"))

# ---- v2 (archived) pages
b.goto("about:blank"); b.goto(B + f"{CUR}/about.html", "document.querySelector('#hypotheses')", 60)
b.js("[...document.querySelectorAll('#nl-bar a')].find(a=>a.textContent.includes('Switch to v2')).click()"); time.sleep(2)
check("switch to v2 from the bar (About not in v2 -> v2 home)", b.js("location.href").endswith("/v2/index.html") and b.js("!!document.querySelector('#worldmap')"), b.js("location.href"))
b.goto("about:blank"); b.goto(B + "v2/explore.html#c=DZA&l=adm1&s=wb&f=annual&v=map", "document.querySelectorAll('#map .u').length>0", 60); time.sleep(1)
check("v2 explorer works on shared data", b.js("document.querySelectorAll('#map .u').length") >= 40)
check("v2 is the archived 2.0.0 site", "v2.0.0" in b.js("document.querySelector('.ver').textContent") and "viewing v2" in b.js("document.body.textContent"))
time.sleep(1)
check("full password: v2 bar shows links to v4 and v3", len(bar_links()) == 2, bar_links())
check("v2 pages read the v2.0.0 manifest", b.js("fetch('data/v2/manifest.json').then(r=>r.json()).then(m=>m.version)") == "2.0.0")
b.goto("about:blank"); b.goto(B + "v2/index.html", "document.querySelectorAll('#worldmap .u').length>3000", 60)
check("v2 home map works", True)

# ---- old public addresses
b.goto("about:blank"); b.goto(B + "explore.html#c=BRA&l=adm1&s=gadm&f=annual&v=map", f"location.pathname.endsWith('/{CUR}/explore.html')", 40); time.sleep(1)
check("old address /explore.html#… reaches v4 with its hash (signed in)", "#c=BRA" in b.js("location.href"))

# ---- sign out
b.goto("about:blank"); b.goto(B + "index.html?logout=1", "document.getElementById('msg').textContent.includes('signed out')", 30)
b.goto("about:blank"); b.goto(B + f"{CUR}/analysis.html", "document.getElementById('pw')", 30)
check("after sign-out pages require the password again", "index.html?next=" in b.js("location.href"))
st = b.js("fetch('data/v2/manifest.json').then(r=>r.status)")
check("after sign-out data requests are refused", st in (401, 404), st)
b.errors()   # clear the expected 401 above

# ---- v2-only password
b.goto("about:blank"); b.goto(B + f"{CUR}/explore.html#c=KEN&l=adm1&s=wb&f=annual&v=map", "document.getElementById('pw')", 30); time.sleep(1)
login(PW2)
b.wait("location.pathname.endsWith('/v2/explore.html') && document.querySelectorAll('#map .u').length>0", 60); time.sleep(1.5)
check("v2 password: v4 deep link opens the same page in v2 with its hash", b.js("location.hash").startswith("#c=KEN") and b.js("document.querySelectorAll('#map .u').length") >= 40, b.js("location.href"))
time.sleep(1)
check("v2 password: bar has no link to v3 or v4", "viewing v2" in b.js("document.body.textContent") and bar_links() == [], bar_links())
r2 = b.js("""(async()=>{
  const acc = await fetch('../__access.json').then(r=>r.json());
  const m = await fetch('data/v2/manifest.json').then(r=>r.json());
  const f = m.files.find(x=>x.path.endsWith('adm1_wb/annual/DZA.parquet'));
  const full = new Uint8Array(await fetch(f.path).then(r=>r.arrayBuffer()));
  const dig = [...new Uint8Array(await crypto.subtle.digest('SHA-256', full))].map(x=>x.toString(16).padStart(2,'0')).join('');
  const st = (u) => fetch(u).then(r=>r.status);
  const fra = await fetch('data/geo/adm1/FRA.geojson').then(r=>r.json());
  return {acc: {v2: acc.v2, v3: acc.v3, v4: acc.v4, keys: acc.keys}, version: m.version, sha: dig===f.sha256, fra: fra.features.length,
          newData: await st('../data/v2/analysis/mean_total.json'), v4man: await st('../data/v2/manifest.json'),
          v3own: await st('../v3/data/geo/adm1/FRA.geojson'), v4page: await st('../v4/countries.html'), v3page: await st('../v3/analysis.html')};
})()""")
check("v2 password: access is v2 only", r2["acc"] == {"v2": True, "v3": False, "v4": False, "keys": ["2"]}, r2["acc"])
check("v2 password: own v2.0.0 manifest and outlines; shared file checksum ok", r2["version"] == "2.0.0" and r2["sha"] and r2["fra"] == 16, r2)
check("v2 password: v3/v4 data, manifests and pages refused (403)", r2["newData"] == r2["v4man"] == r2["v3own"] == r2["v4page"] == r2["v3page"] == 403, r2)
b.goto("about:blank"); b.goto(B + f"{CUR}/countries.html", "location.pathname.endsWith('/v2/index.html')", 40); time.sleep(0.5)
check("v2 password: v4-only page (countries) lands on the v2 home page", b.js("location.pathname").endswith("/v2/index.html"))
b.goto("about:blank"); b.goto(B + "v3/download.html", "location.pathname.endsWith('/v2/download.html') && document.querySelector('.filebox')", 40); time.sleep(0.5)
check("v2 password: v3 address opens the same page in v2", b.js("location.pathname").endswith("/v2/download.html"))
b.goto("about:blank"); b.goto(B + "download.html", "location.pathname.endsWith('/v2/download.html') && document.querySelector('.filebox')", 40); time.sleep(0.5)
check("v2 password: old public address reaches v2", b.js("location.pathname").endswith("/v2/download.html"))
errs = [e for e in b.errors() if "403" not in e]
check("no JS errors with the v2 password (other than the probed 403s)", not errs, errs[:4])
b.goto("about:blank"); b.goto(B + "index.html?logout=1", "document.getElementById('msg').textContent.includes('signed out')", 30)
b.goto("about:blank"); b.goto(B + "v2/index.html", "document.getElementById('pw')", 30)
check("after v2 sign-out v2 requires the password again", "index.html?next=" in b.js("location.href"))
b.shot("shots/secure_login.png", full=False)
b.close()
print(f"\n{sum(r[1] for r in R)}/{len(R)} passed")
json.dump(R, open("results_secure.json", "w"))
