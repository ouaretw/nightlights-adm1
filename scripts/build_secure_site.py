"""Assemble the password-protected site that is published to GitHub Pages.

Layout of the output (default build/pages/nightlights-adm1/, served at BASE):
  index.html, login.js, login.css, sw.js, auth.json   public sign-in shell (site_auth/)
  404.html, robots.txt, <old page>.html               public redirects to the sign-in page
  v4/**.enc       current site (build/site without data/)
  v3/**.enc       archived v3.0.0 site (archive/site_v3.0.0/)
  v2/**.enc       archived v2.0.0 site (archive/site_v2.0.0/)
  data/**.enc     data files shared by the versions (build/site/data/)
  vN/data/**.enc  an archived version's own copy of a data file that a later version changed

Which data files an archived version reads is fixed by its list of published files with their
git blob hashes (archive/site_vX_data_files.txt). A file identical in the current build is
shared; otherwise the archived version gets its own copy, taken from the archive stores in
STORES and checked against the hash. The build fails if a copy cannot be found.

Every non-public file is encrypted with AES-256-GCM under one of two random content keys:
  key "2"  v2 pages, every data file v2 reads (shared or own copy)
  key "3"  everything else: v3 and v4 pages, and data files only they read
File format: b"NLE2" + key id (1 byte) + 12-byte nonce + ciphertext + 16-byte tag (the first
5 bytes are authenticated as associated data).

Passwords (each turned into a wrapping key with PBKDF2-HMAC-SHA-256, 600,000 iterations,
its own random salt; auth.json holds the content keys wrapped under each password):
  full access (all versions): NLADM1_SITE_PASSWORD    or secrets/site_password.txt (required)
  v2 only:                    NLADM1_SITE_PASSWORD_V2 or secrets/site_password_v2.txt (optional)
Usage:
    python scripts/build_secure_site.py [--out build/pages/nightlights-adm1] [--base /nightlights-adm1/]
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import secrets
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "build" / "site"
ARCH = ROOT / "archive"
AUTH = ROOT / "site_auth"
ITER = 600_000
CHECK_TEXT = "nightlights-adm1:signed-in"
OLD_PAGES = ["explore", "analysis", "about", "download", "methods", "integration", "docs"]   # public before v3.0

CURRENT = "v4"
# id -> pages, label, content key, list of the data files it published (None: the current build)
VERSIONS = {
    "v4": {"pages": SITE, "label": "v4 (current)", "key": "3", "data_list": None},
    "v3": {"pages": ARCH / "site_v3.0.0", "label": "v3 (archived 2026-11-23)", "key": "3", "data_list": ARCH / "site_v3.0.0_data_files.txt"},
    "v2": {"pages": ARCH / "site_v2.0.0", "label": "v2 (archived 2026-11-21)", "key": "2", "data_list": ARCH / "site_v2.0.0_data_files.txt"},
}
SKIP_PAGES = {"manifest_v2.0.0.json", "manifest_v3.0.0.json", ".nojekyll"}


def stores(rel: str) -> list[Path]:
    """Where an archived copy of data file `rel` (data/...) may be kept."""
    out = [ARCH / "data_v3.0.0" / rel[len("data/"):]]
    if rel == "data/v2/manifest.json":
        out += [ARCH / "site_v3.0.0" / "manifest_v3.0.0.json", ARCH / "site_v2.0.0" / "manifest_v2.0.0.json"]
    return out


def password(env: str, file: str, required: bool = True) -> str | None:
    pw = os.environ.get(env)
    if not pw:
        f = ROOT / "secrets" / file
        if not f.exists():
            if required:
                raise SystemExit(f"No password: set {env} or create secrets/{file}")
            return None
        pw = f.read_text(encoding="utf-8").strip()
    if len(pw) < 12:
        raise SystemExit(f"Password in {env} / secrets/{file} too short (minimum 12 characters)")
    return pw


def git_blob(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def read_list(p: Path) -> dict[str, str]:
    rows = [l.split(" ", 1) for l in p.read_text(encoding="utf-8").splitlines() if l and not l.startswith("#")]
    return {path: h for h, path in rows}


def bar(version: str, page: str) -> str:
    """Version bar injected into every page. Links to versions that need a key the page's own
    key does not imply start hidden; a small script shows them if this browser holds that key."""
    me = VERSIONS[version]
    links = []
    for vid, v in VERSIONS.items():
        if vid == version:
            continue
        target = page if (v["pages"] / page).exists() else "index.html"
        hidden = v["key"] != me["key"] and v["key"] != "2"
        links.append(f'<a data-key="{v["key"]}" style="color:#E5AD4E" href="../{vid}/{target}"{" hidden" if hidden else ""}>Switch to {v["label"]}</a>')
    reveal = ('<script>fetch("../__access.json").then(function(r){return r.json()}).then(function(a){'
              'document.querySelectorAll("#nl-bar a[data-key]").forEach(function(e){if(a.keys.indexOf(e.dataset.key)>=0)e.hidden=false})})'
              '.catch(function(){})</script>')
    return (f'<div id="nl-bar" style="background:#11263B;color:#DCE6ED;font:500 13px/1.4 \'IBM Plex Sans\',system-ui,sans-serif;'
            f'padding:6px 16px;display:flex;flex-wrap:wrap;gap:6px 16px;justify-content:center" role="note">'
            f'<span>Night Lights ADM1 · viewing <b style="color:#fff">{me["label"]}</b></span>{"".join(links)}'
            f'<a style="color:#DCE6ED" href="../index.html?logout=1">Sign out</a></div>{reveal}')


def inject(html: str, version: str, page: str) -> str:
    html = html.replace("<head>", '<head>\n<meta name="robots" content="noindex, nofollow">', 1)
    return re.sub(r"(<body[^>]*>)", lambda m: m.group(1) + bar(version, page), html, count=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "build" / "pages" / "nightlights-adm1"))
    ap.add_argument("--base", default="/nightlights-adm1/")
    a = ap.parse_args()
    out = Path(a.out).resolve()
    if ROOT / "build" not in out.parents:
        raise SystemExit("--out must be inside build/")
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    pw_full = password("NLADM1_SITE_PASSWORD", "site_password.txt")
    pw_v2 = password("NLADM1_SITE_PASSWORD_V2", "site_password_v2.txt", required=False)
    if pw_v2 == pw_full:
        raise SystemExit("The v2-only password must differ from the full-access password")
    keys = {"2": secrets.token_bytes(32), "3": secrets.token_bytes(32)}
    aes = {k: AESGCM(v) for k, v in keys.items()}

    def seal(data: bytes, kid: str) -> bytes:
        head, iv = b"NLE2" + kid.encode(), secrets.token_bytes(12)
        return head + iv + aes[kid].encrypt(iv, data, head)

    def login(pw: str, kids: list[str]) -> dict:
        salt, iv = secrets.token_bytes(16), secrets.token_bytes(12)
        kek = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=ITER).derive(pw.encode("utf-8"))
        body = json.dumps({"keys": {k: base64.b64encode(keys[k]).decode() for k in kids}}).encode()
        return {"salt": base64.b64encode(salt).decode(),
                "wrapped": base64.b64encode(iv + AESGCM(kek).encrypt(iv, body, b"nladm1-login")).decode()}

    # current data files and their blobs
    cur = {p.relative_to(SITE).as_posix(): p for p in (SITE / "data").rglob("*") if p.is_file()}
    cur_blob = {rel: git_blob(p.read_bytes()) for rel, p in cur.items()}
    data_key = {rel: "3" for rel in cur}          # raised to "2" when v2 reads the shared file
    own = {}                                       # version -> {rel: source path}
    for vid, v in VERSIONS.items():
        if v["data_list"] is None:
            continue
        own[vid] = {}
        for rel, h in read_list(v["data_list"]).items():
            if cur_blob.get(rel) == h:
                if v["key"] == "2":
                    data_key[rel] = "2"
                continue
            src = next((s for s in stores(rel) if s.exists() and git_blob(s.read_bytes()) == h), None)
            if src is None:
                raise SystemExit(f"{vid}: no archived copy of {rel} (blob {h}); add it to archive/data_*/ (see stores())")
            own[vid][rel] = src

    jobs = []   # (source, destination, (version, page) to inject the bar or None, key id)
    for rel, p in cur.items():
        jobs.append((p, out / (rel + ".enc"), None, data_key[rel]))
    for vid, files in own.items():
        for rel, src in files.items():
            jobs.append((src, out / vid / (rel + ".enc"), None, VERSIONS[vid]["key"]))
    for vid, v in VERSIONS.items():
        for p in v["pages"].rglob("*"):
            rel = p.relative_to(v["pages"]).as_posix()
            if not p.is_file() or p.name in SKIP_PAGES or rel.startswith("data/"):
                continue
            jobs.append((p, out / vid / (rel + ".enc"), (vid, rel) if rel.endswith(".html") else None, v["key"]))

    def run(job):
        src, dst, tr, kid = job
        data = src.read_bytes()
        if tr:
            data = inject(data.decode("utf-8"), *tr).encode("utf-8")
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(seal(data, kid))
        return len(data)

    with ThreadPoolExecutor(max_workers=8) as ex:
        total = sum(ex.map(run, jobs))

    # public shell
    build = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    shutil.copyfile(AUTH / "index.html", out / "index.html")
    shutil.copyfile(AUTH / "login.css", out / "login.css")
    login_js = (AUTH / "login.js").read_text(encoding="utf-8")
    assert "__CURRENT__" in login_js
    (out / "login.js").write_text(login_js.replace("__CURRENT__", CURRENT), encoding="utf-8")
    sw = (AUTH / "sw.js").read_text(encoding="utf-8")
    for tok in ('"__BUILD__"', '{"__OWN__": 0}', '{"__VKEYS__": 0}', '"__FALLBACK__"'):
        assert tok in sw, tok
    sw = (sw.replace('"__BUILD__"', json.dumps(build))
            .replace('{"__OWN__": 0}', json.dumps({vid: sorted(f) for vid, f in own.items()}))
            .replace('{"__VKEYS__": 0}', json.dumps({vid: v["key"] for vid, v in VERSIONS.items()}))
            .replace('"__FALLBACK__"', json.dumps("v2")))
    (out / "sw.js").write_text(sw, encoding="utf-8")
    logins = [login(pw_full, ["2", "3"])] + ([login(pw_v2, ["2"])] if pw_v2 else [])
    (out / "auth.json").write_text(json.dumps({
        "format": "NLE2", "kdf": "PBKDF2-HMAC-SHA-256", "iterations": ITER, "cipher": "AES-256-GCM",
        "logins": logins, "checks": {k: base64.b64encode(seal(CHECK_TEXT.encode(), k)).decode() for k in keys},
        "check_text": CHECK_TEXT, "build": build}, indent=1), encoding="utf-8")
    redirect = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="robots" content="noindex, nofollow">'
                '<title>Night Lights ADM1</title></head><body><script>{js}</script>'
                '<p style="font-family:sans-serif;padding:2em">Opening the <a href="{base}index.html">sign-in page</a>…</p></body></html>')
    for page in OLD_PAGES:          # old public addresses keep working (after sign-in), with their #hash
        (out / f"{page}.html").write_text(redirect.format(base=a.base, js=(
            f'location.replace("index.html?next={CURRENT}/{page}.html"+location.hash)')), encoding="utf-8")
    (out / "404.html").write_text(redirect.format(base=a.base, js=(
        f'var B={json.dumps(a.base)},p=location.pathname,r=p.indexOf(B)===0?p.slice(B.length):"";'
        'if(/^(v[0-9]+|data)\\//.test(r))location.replace(B+"index.html?next="+encodeURIComponent(r+location.search)+location.hash);'
        'else location.replace(B+"index.html");')), encoding="utf-8")
    (out / "robots.txt").write_text("User-agent: *\nDisallow: /\n", encoding="utf-8")
    (out / ".nojekyll").write_text("", encoding="utf-8")
    n_enc = sum(1 for _ in out.rglob("*.enc"))
    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
    by_key = {k: sum(1 for j in jobs if j[3] == k) for k in keys}
    print(f"encrypted {n_enc} files ({total / 1e6:,.0f} MB plaintext; key 2: {by_key['2']}, key 3: {by_key['3']}); "
          f"own copies: {', '.join(f'{v} {len(f)}' for v, f in own.items())}; "
          f"logins: full{' + v2-only' if pw_v2 else ' only (no v2-only password)'}; output {size / 1e6:,.0f} MB at {out}")


if __name__ == "__main__":
    main()
