// Countries page: one row per economy from data/v2/analysis/national.json (exact national sums
// of the World Bank ADM1 rows, WDI population and GDP, IMF WEO April 2023 groups) and
// country_outlines.json (provinces with a map outline). Nothing is estimated here.
import { esc, fmt, fmtExact, pct, showTip, downloadCsv } from "./carto.js";

const $ = (id) => document.getElementById(id);
const tip = $("anTip");
const C1 = "#0F86A0", C2 = "#B87A12", C3 = "#6E5BB8", INK = "#11263B", LIGHT = "#C3D0DA";
const IMF = { advanced: "Advanced", emde: "EMDE", not_classified: "Not classified" };
const COLS = [
  { k: "name", label: "Economy", text: true },
  { k: "imf", label: "IMF group", text: true, f: (v) => IMF[v] ?? "" },
  { k: "sum", label: "Total radiance", f: (v) => fmt(v) },
  { k: "mean", label: "Mean radiance", f: (v) => (v == null ? "" : d3.format(".3~r")(v)) },
  { k: "pc", label: "Per person", f: (v) => (v == null ? "" : d3.format(".3~r")(v)) },
  { k: "pop", label: "Population", f: (v) => fmt(v) },
  { k: "gdppc", label: "GDP pc, PPP $", f: (v) => (v == null ? "" : d3.format(",.0f")(v)) },
  { k: "cov", label: "Valid coverage", f: (v) => (v == null ? "" : pct(v)) },
  { k: "prov", label: "Provinces (outlined)", f: (v, r) => `${r.n_adm1}${r.n_out != null && r.n_out < r.n_adm1 ? ` <span class="muted">(${r.n_out})</span>` : ""}` },
];
const st = { year: null, group: "all", q: "", sort: "sum", dir: -1, sel: null };
let N = null, O = {};

function rows() {
  const i = N.years.indexOf(st.year);
  return Object.entries(N.economies).map(([iso, e]) => ({
    iso, name: e.name, imf: e.imf, sum: e.sum[i], mean: e.mean[i], pop: e.pop[i], gdppc: e.gdppc[i], cov: e.cov[i],
    pc: e.sum[i] != null && e.pop[i] > 0 ? e.sum[i] / e.pop[i] : null, n_adm1: O[iso]?.n_adm1 ?? e.n_adm1, n_out: O[iso]?.n_outlined ?? null,
    prov: O[iso]?.n_adm1 ?? e.n_adm1, note: e.note,
  }));
}

function renderTable() {
  const q = st.q.trim().toLowerCase();
  let r = rows().filter((x) => (st.group === "all" || x.imf === st.group) && (!q || x.name.toLowerCase().includes(q) || x.iso.toLowerCase() === q));
  const c = COLS.find((x) => x.k === st.sort);
  r.sort((a, b) => {
    const va = a[st.sort], vb = b[st.sort];
    if (va == null && vb == null) return a.name.localeCompare(b.name);
    if (va == null) return 1; if (vb == null) return -1;
    return (c.text ? String(va).localeCompare(String(vb)) : va - vb) * st.dir;
  });
  const head = COLS.map((x) => `<th class="${x.text ? "" : "num"}" aria-sort="${x.k === st.sort ? (st.dir > 0 ? "ascending" : "descending") : "none"}">` +
    `<button type="button" class="th-sort" data-sort="${x.k}">${esc(x.label)}${x.k === st.sort ? (st.dir > 0 ? " ▲" : " ▼") : ""}</button></th>`).join("");
  const body = r.map((x, k) => `<tr data-iso="${x.iso}" tabindex="0"${x.iso === st.sel ? ' class="sel"' : ""}><td class="num muted">${k + 1}</td>` +
    COLS.map((cc) => `<td class="${cc.text ? "" : "num"}">${cc.k === "name" ? `${esc(x.name)} <span class="muted">${x.iso}</span>` : cc.f ? cc.f(x[cc.k], x) : esc(x[cc.k] ?? "")}</td>`).join("") + "</tr>").join("");
  $("ctTable").innerHTML = `<table><thead><tr><th class="num">#</th>${head}</tr></thead><tbody>${body}</tbody></table>`;
  $("ctTitle").textContent = `${st.group === "all" ? "All economies" : IMF[st.group] + " economies"}, ${st.year}`;
  const noVal = r.filter((x) => x.sum == null).length, noPop = r.filter((x) => x.pop == null).length;
  $("ctCap").innerHTML = `${r.length} economies. ${noVal ? `${noVal} without a national total this year (a province had no valid observation); ` : ""}${noPop ? `${noPop} without WDI population. ` : ""}
    Click a column to sort, a row for the country profile. Units: total nW·cm⁻²·sr⁻¹ × px; mean nW·cm⁻²·sr⁻¹; per person total ÷ population.
    “Provinces (outlined)”: number of World Bank ADM1 units, and in brackets how many have a map outline when fewer.`;
  $("ctTable").querySelectorAll("[data-sort]").forEach((b) => b.addEventListener("click", () => {
    const k = b.dataset.sort; if (st.sort === k) st.dir = -st.dir; else { st.sort = k; st.dir = COLS.find((x) => x.k === k).text ? 1 : -1; }
    renderTable();
  }));
  $("ctTable").querySelectorAll("tr[data-iso]").forEach((tr) => {
    const go = () => { st.sel = tr.dataset.iso; history.replaceState(null, "", `#c=${st.sel}`); renderTable(); renderProfile(); };
    tr.addEventListener("click", go); tr.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
  });
  st.export = r;
}

function line(el, { series, years, fmtY, legend = false }) {
  el.innerHTML = "";
  const pts = series.flatMap((s) => s.values.filter((v) => v.v != null));
  if (!pts.length) { el.innerHTML = '<p class="map-msg">No values.</p>'; return; }
  const W = Math.max(260, el.clientWidth || 400), H = el.clientHeight || 150;
  const m = { t: 8, r: legend ? 86 : 12, b: 22, l: 52 };
  const x = d3.scaleLinear().domain(d3.extent(years)).range([m.l, W - m.r]);
  const y = d3.scaleLinear().domain(d3.extent(pts, (p) => p.v)).nice(4).range([H - m.b, m.t]);
  const svg = d3.select(el).append("svg").attr("viewBox", `0 0 ${W} ${H}`).attr("role", "img").attr("aria-label", series.map((s) => s.label).join(", "));
  svg.append("g").attr("class", "axis").attr("transform", `translate(0,${H - m.b})`).call(d3.axisBottom(x).ticks(Math.min(6, years.length)).tickFormat(d3.format("d")));
  svg.append("g").attr("class", "axis").attr("transform", `translate(${m.l},0)`).call(d3.axisLeft(y).ticks(4).tickFormat(fmtY));
  const ln = d3.line().defined((d) => d.v != null).x((d) => x(d.t)).y((d) => y(d.v));
  for (const s of series) {
    svg.append("path").attr("d", ln(s.values)).attr("fill", "none").attr("stroke", s.color).attr("stroke-width", 2).attr("stroke-linejoin", "round");
    if (legend) {
      const last = [...s.values].reverse().find((d) => d.v != null);
      if (last) svg.append("text").attr("class", "pt-label").attr("x", x(last.t) + 6).attr("y", y(last.v)).attr("dy", "0.35em").text(s.label);
    }
  }
  const cross = svg.append("line").attr("y1", m.t).attr("y2", H - m.b).attr("stroke", LIGHT).attr("visibility", "hidden");
  svg.append("rect").attr("x", m.l).attr("y", m.t).attr("width", W - m.l - m.r).attr("height", H - m.t - m.b).attr("fill", "transparent")
    .on("mousemove", (ev) => {
      const t = Math.round(x.invert(d3.pointer(ev)[0])); cross.attr("x1", x(t)).attr("x2", x(t)).attr("visibility", "visible");
      showTip(tip, `<b>${t}</b>` + series.map((s) => { const d = s.values.find((v) => v.t === t); return `<br><span style="color:${s.color}">●</span> ${esc(s.label)}: <span class="v">${d?.v == null ? "NA" : esc(s.tipF ? s.tipF(d.v) : fmtY(d.v))}</span>`; }).join(""), ev);
    }).on("mouseleave", () => { cross.attr("visibility", "hidden"); showTip(tip, null); });
}

function renderProfile() {
  const iso = st.sel, e = N.economies[iso];
  if (!e) return;
  const i = N.years.indexOf(st.year), ys = N.years;
  $("ctpName").textContent = `${e.name} (${iso})`;
  $("ctpMeta").innerHTML = `${esc(IMF[e.imf] ?? "")}${e.imf_region ? ` · ${esc(e.imf_region)}` : ""}${e.wb_region ? ` · World Bank region: ${esc(e.wb_region)}` : ""}${e.note ? `<br><span class="muted">${esc(e.note)}</span>` : ""}`;
  const all = rows(), rk = (k) => { const v = all.filter((r) => r[k] != null).sort((a, b) => b[k] - a[k]); const p = v.findIndex((r) => r.iso === iso); return p < 0 ? null : [p + 1, v.length]; };
  const stat = (lab, v, r) => `<div><span class="label">${lab}, ${st.year}</span><b class="num">${v}</b>${r ? `<span class="muted">rank ${r[0]} of ${r[1]}</span>` : ""}</div>`;
  const pc = e.sum[i] != null && e.pop[i] > 0 ? e.sum[i] / e.pop[i] : null;
  $("ctpStats").innerHTML = stat("Total radiance", e.sum[i] == null ? "NA" : fmt(e.sum[i]), rk("sum")) + stat("Mean radiance", e.mean[i] == null ? "NA" : d3.format(".3~r")(e.mean[i]), rk("mean")) +
    stat("Per person", pc == null ? "NA" : d3.format(".3~r")(pc), rk("pc")) + stat("Provinces", `${O[iso]?.n_adm1 ?? e.n_adm1}`, null);
  const ser = (arr) => ys.map((t, k) => ({ t, v: arr[k] }));
  line($("ctp1"), { series: [{ label: "Total radiance", color: C1, values: ser(e.sum) }], years: ys, fmtY: d3.format("~s"), });
  line($("ctp2"), { series: [{ label: "Mean radiance", color: C1, values: ser(e.mean) }], years: ys, fmtY: d3.format(".2~r") });
  // index on a common base: first year where all three are present
  const k0 = ys.findIndex((_, k) => e.sum[k] > 0 && e.pop[k] > 0 && e.gdp[k] > 0);
  const idx = (arr) => ys.map((t, k) => ({ t, v: k0 >= 0 && arr[k] != null ? (100 * arr[k]) / arr[k0] : null }));
  if (k0 >= 0) line($("ctp3"), { legend: true, years: ys, fmtY: d3.format(".0f"), series: [
    { label: "Lights", color: C1, values: idx(e.sum), tipF: (v) => d3.format(".1f")(v) },
    { label: "Population", color: C2, values: idx(e.pop), tipF: (v) => d3.format(".1f")(v) },
    { label: "GDP (PPP)", color: C3, values: idx(e.gdp), tipF: (v) => d3.format(".1f")(v) }] });
  else $("ctp3").innerHTML = '<p class="map-msg">Population or GDP not reported by WDI for this economy.</p>';
  const exIso = iso === "TWN" ? "CHN" : iso;
  $("ctpExplore").href = `explore.html#c=${exIso}&l=adm1&s=wb&f=annual&v=map&p=${st.year}`;
  $("ctpMT").href = `analysis.html#d=${exIso}`;
  $("ctpMT").hidden = (O[exIso]?.n_adm1 ?? e.n_adm1) < 2;
}

async function init() {
  try {
    [N, O] = await Promise.all(["data/v2/analysis/national.json", "data/v2/analysis/country_outlines.json"].map((u) => fetch(u).then((r) => { if (!r.ok) throw new Error(u); return r.json(); })));
  } catch (err) { console.error(err); $("ctTable").innerHTML = '<p class="map-msg">The country data could not be loaded.</p>'; return; }
  // default year: the latest year in which at least 150 economies have WDI GDP per capita
  const i0 = [...N.years.keys()].reverse().find((k) => Object.values(N.economies).filter((e) => e.gdppc[k] != null).length >= 150);
  st.year = N.years[i0 ?? N.years.length - 1];
  $("ctYear").innerHTML = N.years.map((y) => `<option value="${y}"${y === st.year ? " selected" : ""}>${y}</option>`).join("");
  $("ctYear").addEventListener("change", (e) => { st.year = +e.target.value; renderTable(); renderProfile(); });
  document.querySelectorAll("#ctGroup [data-g]").forEach((b) => b.addEventListener("click", () => {
    st.group = b.dataset.g; document.querySelectorAll("#ctGroup [data-g]").forEach((x) => x.setAttribute("aria-pressed", x === b)); renderTable();
  }));
  $("ctFind").addEventListener("input", (e) => { st.q = e.target.value; renderTable(); });
  $("ctExport").addEventListener("click", () => downloadCsv(st.export.map((r) => ({ iso3: r.iso, economy: r.name, year: st.year, imf_group: r.imf, ntl_sum: r.sum, ntl_mean: r.mean,
    ntl_sum_per_capita: r.pc, pop: r.pop, gdp_pc_ppp: r.gdppc, coverage: r.cov, n_adm1: r.n_adm1, n_adm1_outlined: r.n_out })),
    ["iso3", "economy", "year", "imf_group", "ntl_sum", "ntl_mean", "ntl_sum_per_capita", "pop", "gdp_pc_ppp", "coverage", "n_adm1", "n_adm1_outlined"], `countries_${st.year}.csv`));
  const h = new URLSearchParams(location.hash.slice(1)).get("c");
  st.sel = h && N.economies[h] ? h : "USA";
  renderTable(); renderProfile();
  let t; addEventListener("resize", () => { clearTimeout(t); t = setTimeout(renderProfile, 200); });
}
init();
