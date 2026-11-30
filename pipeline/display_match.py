"""Exact, accent-insensitive name matching of source districts to current WB-GAD ADM2
polygons, used only to draw map outlines (build_adm1_from_districts.py). It never
changes the GADM crosswalk or any published value.

Why: build_gadm.py's fuzzy pass skips a district when several current names are
similar (Haute-Savoie ~ Savoie), and the current WB-GAD layer stores some letters
as U+FFFD (Norwegian 'B�rum' for Baerum), so those districts got no polygon and
their province had no outline (e.g. France: Rhone-Alpes; Norway: most counties).

Rule: a source district is matched to a current ADM2 polygon of the same country
only if their names are identical after normalisation (accents removed; ae/oe/aa
spellings of Nordic letters; U+FFFD in the current name matches one such letter),
and that polygon is the only one in the country with that name and is not already
used by another district.
"""
import re
import unicodedata

import pandas as pd

_NORDIC = {"æ": "ae", "ø": "oe", "å": "aa", "ä": "ae", "ö": "oe", "ü": "ue", "Æ": "ae", "Ø": "oe", "Å": "aa",
           "Ä": "ae", "Ö": "oe", "Ü": "ue", "ß": "ss"}
_WILD = "�"


def norm(s: str) -> str:
    """Lower-case ASCII letters; Nordic/German letters spelt out (ae, oe, aa)."""
    s = "".join(_NORDIC.get(c, c) for c in str(s))
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z]", "", s)


def pattern(current: str) -> re.Pattern:
    """Regex for a current name; U+FFFD stands for one non-ASCII letter of any spelling."""
    parts = []
    for chunk in re.split(f"({_WILD})", str(current)):
        parts.append("(?:ae|oe|aa|ue|a|o|e|u|i|y)?" if chunk == _WILD else re.escape(norm(chunk)))
    return re.compile("".join(parts))


def exact_matches(xw: pd.DataFrame, wb2) -> pd.Series:
    """Source ADM2CD_c -> current ADM2CD_c for districts without an ADM2 polygon in
    the crosswalk (geom_ref not 'ADM2:...'), by the rule in the module docstring."""
    out = {}
    used = set(xw.geom_ref[xw.geom_ref.str.startswith("ADM2:")].str[5:])
    todo = xw[~xw.geom_ref.str.startswith("ADM2:")]
    for iso, sub in todo.groupby("ISO_A3"):
        cur = wb2[(wb2.ISO_A3 == iso)]
        if cur.empty:
            continue
        pats = [(c, pattern(n)) for c, n in zip(cur.ADM2CD_c, cur.NAM_2)]
        for r in sub.itertuples():
            k = norm(r.NAM_2)
            if not k:
                continue
            hits = [c for c, p in pats if p.fullmatch(k)]
            if len(hits) == 1 and hits[0] not in used:
                out[r.ADM2CD_c] = hits[0]
    s = pd.Series(out, dtype=str)
    # a current polygon claimed by two source districts is ambiguous: drop both
    dup = s[s.duplicated(keep=False)]
    return s.drop(dup.index)
