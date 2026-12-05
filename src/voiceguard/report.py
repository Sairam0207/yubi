"""Self-contained HTML audit dashboard (no server, no CDN - opens offline)."""
from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from .policy import PolicySet

QUEUE_LIMIT = 1000

_CSS = """
:root{color-scheme:light;
--page:#f5f6f8;--surface:#ffffff;--surface-2:#f9fafb;--ink:#16181d;--ink-2:#5f6672;--ink-3:#8a909b;
--line:#e6e8ec;--grid:#eceef1;--axis:#c9cdd4;--ring:rgba(11,11,11,.08);
--bar:#257de0;--bar-track:#e8f1fc;--s1:#257de0;--s2:#f47230;--s3:#00b894;
--good:#0aac23;--good-bg:#e7f6ea;--good-ink:#006c10;--warn:#fbb315;--warn-bg:#fff5dc;--warn-ink:#7a5200;
--bad:#dc3c3d;--bad-bg:#fdeceb;--bad-ink:#a3201f;--sev-c:#dc3c3d;--sev-h:#f18a59;--sev-m:#fbb315;--sev-l:#9aa1ab;
--shadow:0 1px 2px rgba(16,24,40,.04),0 1px 3px rgba(16,24,40,.06)}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])){color-scheme:dark;
--page:#0e0f11;--surface:#18191c;--surface-2:#1e2024;--ink:#eceef1;--ink-2:#a3a9b3;--ink-3:#7c828c;
--line:#2a2c31;--grid:#26282c;--axis:#43464c;--ring:rgba(255,255,255,.08);
--bar:#338ced;--bar-track:#1c2a3b;--s1:#338ced;--s2:#e76624;--s3:#00a888;
--good-bg:#12301a;--good-ink:#53c556;--warn-bg:#3a2e10;--warn-ink:#fbc94d;--bad-bg:#3a1617;--bad-ink:#f28b8b;
--shadow:none}}
:root[data-theme="dark"]{color-scheme:dark;
--page:#0e0f11;--surface:#18191c;--surface-2:#1e2024;--ink:#eceef1;--ink-2:#a3a9b3;--ink-3:#7c828c;
--line:#2a2c31;--grid:#26282c;--axis:#43464c;--ring:rgba(255,255,255,.08);
--bar:#338ced;--bar-track:#1c2a3b;--s1:#338ced;--s2:#e76624;--s3:#00a888;
--good-bg:#12301a;--good-ink:#53c556;--warn-bg:#3a2e10;--warn-ink:#fbc94d;--bad-bg:#3a1617;--bad-ink:#f28b8b;
--shadow:none}
*{box-sizing:border-box}
body{margin:0;background:var(--page);color:var(--ink);font:14px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
-webkit-font-smoothing:antialiased}
main{max-width:1240px;margin:0 auto;padding:0 20px 64px}
.mono{font-family:ui-monospace,SFMono-Regular,Consolas,monospace}
.num{font-variant-numeric:tabular-nums}
/* header */
.top{display:flex;align-items:center;gap:16px;padding:22px 0 18px;flex-wrap:wrap}
.brand{display:flex;align-items:center;gap:12px;min-width:0}
.logo{width:40px;height:40px;border-radius:10px;background:var(--bar);display:grid;place-items:center;flex:none}
.brand h1{margin:0;font-size:20px;font-weight:650;letter-spacing:-.01em}
.brand p{margin:0;color:var(--ink-2);font-size:13px}
.meta{display:flex;gap:6px;flex-wrap:wrap;margin-left:auto;align-items:center}
.chip{font-size:12px;color:var(--ink-2);background:var(--surface);border:1px solid var(--line);border-radius:99px;padding:3px 10px;white-space:nowrap}
.chip b{color:var(--ink);font-weight:600}
.btn{font:inherit;font-size:12px;color:var(--ink);background:var(--surface);border:1px solid var(--line);border-radius:8px;
padding:5px 10px;cursor:pointer}.btn:hover{background:var(--surface-2)}
/* cards */
.grid{display:grid;gap:16px}
.card{background:var(--surface);border:1px solid var(--line);border-radius:14px;padding:20px;box-shadow:var(--shadow);min-width:0}
.card h2{margin:0;font-size:15px;font-weight:600}
.card .hint{margin:2px 0 16px;color:var(--ink-2);font-size:12.5px}
section{margin-top:16px}
.cols-2{grid-template-columns:minmax(0,1.15fr) minmax(0,1fr)}
.cols-3{grid-template-columns:repeat(3,minmax(0,1fr))}
@media(max-width:980px){.cols-2,.cols-3{grid-template-columns:minmax(0,1fr)}}
/* verdict */
.verdict{display:grid;grid-template-columns:auto minmax(0,1fr);gap:32px;align-items:center}
@media(max-width:760px){.verdict{grid-template-columns:minmax(0,1fr);gap:18px}}
.hero .l{color:var(--ink-2);font-size:13px}
.hero .v{font-size:52px;font-weight:650;line-height:1.05;letter-spacing:-.02em}
.hero .s{color:var(--ink-2);font-size:13px;margin-top:4px}
.seg{display:flex;gap:2px;height:28px;border-radius:6px;overflow:hidden}
.seg>div{display:flex;align-items:center;padding-left:8px;font-size:12px;font-weight:600;min-width:0;white-space:nowrap;color:#fff}
.seg .PASS{background:var(--good)}.seg .REVIEW{background:var(--warn);color:#0b0b0b}.seg .BLOCK{background:var(--bad)}
.legend{display:flex;gap:18px;flex-wrap:wrap;margin-top:12px;font-size:13px;color:var(--ink-2)}
.legend span{display:inline-flex;align-items:center;gap:7px}
.legend b{color:var(--ink);font-weight:600}
.sw{width:10px;height:10px;border-radius:3px;display:inline-block;flex:none}
.decide{margin-top:14px;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
@media(max-width:620px){.decide{grid-template-columns:minmax(0,1fr)}}
.decide div{border:1px solid var(--line);border-radius:10px;padding:10px 12px;font-size:12.5px;color:var(--ink-2)}
.decide b{display:block;color:var(--ink);font-size:13px;margin-bottom:2px}
/* kpis */
.kpis{grid-template-columns:repeat(5,minmax(0,1fr))}
@media(max-width:1100px){.kpis{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media(max-width:620px){.kpis{grid-template-columns:repeat(2,minmax(0,1fr))}}
.kpi{padding:16px 18px}
.kpi .l{color:var(--ink-2);font-size:12.5px}
.kpi .v{font-size:26px;font-weight:650;margin-top:2px;letter-spacing:-.01em}
.kpi .s{color:var(--ink-3);font-size:12px;margin-top:2px}
.ok{display:inline-flex;align-items:center;gap:6px;color:var(--good-ink)}
.no{display:inline-flex;align-items:center;gap:6px;color:var(--bad-ink)}
/* bar list */
.bars{display:grid;gap:4px}
.brow{display:grid;grid-template-columns:minmax(0,270px) minmax(0,1fr);gap:12px;align-items:center;padding:4px 6px;border-radius:8px;cursor:default}
.brow:hover{background:var(--surface-2)}
.blabel{display:flex;align-items:center;gap:8px;min-width:0;font-size:13px}
.blabel .id{color:var(--ink-3);font-size:12px;width:28px;flex:none}
.blabel .nm{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.btrack{display:flex;align-items:center;gap:8px;min-width:0;padding-right:64px}
.bw{flex:none}.bfill{height:16px;background:var(--bar);border-radius:0 4px 4px 0;min-width:2px}
.bval{font-size:12.5px;color:var(--ink-2);font-variant-numeric:tabular-nums;white-space:nowrap}
.sev{display:inline-flex;align-items:center;gap:5px;font-size:11px;color:var(--ink-2);text-transform:capitalize;white-space:nowrap}
.sev i{width:8px;height:8px;border-radius:2px;display:inline-block}
.sev.critical i{background:var(--sev-c)}.sev.high i{background:var(--sev-h)}.sev.medium i{background:var(--sev-m)}.sev.low i{background:var(--sev-l)}
@media(max-width:620px){.brow{grid-template-columns:minmax(0,1fr)}.brow .btrack{padding-left:36px}}
/* tables */
table{width:100%;border-collapse:collapse;font-size:13px}
th{text-align:left;color:var(--ink-2);font-weight:500;font-size:12px;padding:0 8px 8px;border-bottom:1px solid var(--line);white-space:nowrap}
td{padding:9px 8px;border-bottom:1px solid var(--grid);vertical-align:middle}
tr:last-child td{border-bottom:0}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
.meter{display:flex;align-items:center;gap:8px;justify-content:flex-end}
.meter .t{width:64px;height:6px;border-radius:99px;background:var(--bar-track);overflow:hidden;flex:none}
.meter .f{height:100%;background:var(--bar);border-radius:99px}
.meter.low .f{background:var(--warn)}
.flag{display:inline-flex;align-items:center;gap:4px;font-size:11px;color:var(--warn-ink);background:var(--warn-bg);border-radius:99px;padding:1px 7px;margin-left:6px;white-space:nowrap}
.scroll{overflow-x:auto}
/* checks */
.checks{display:grid;gap:2px}
.check{display:flex;align-items:center;gap:10px;padding:8px 0;border-bottom:1px solid var(--grid);font-size:13px}
.check:last-child{border-bottom:0}
.check .txt{flex:1;min-width:0}.check .txt small{display:block;color:var(--ink-3);font-size:12px}
.check .val{font-variant-numeric:tabular-nums;color:var(--ink-2);white-space:nowrap}
.ic{width:20px;height:20px;border-radius:99px;display:grid;place-items:center;flex:none}
.ic.ok{background:var(--good-bg)}.ic.no{background:var(--bad-bg)}.ic.info{background:var(--surface-2);border:1px solid var(--line)}
/* latency */
.lat{display:grid;gap:10px;margin-top:4px}
.lat .r{display:grid;grid-template-columns:44px minmax(0,1fr) 64px;gap:10px;align-items:center;font-size:12.5px}
.lat .r span:first-child{color:var(--ink-2)}
.lat .tr{height:8px;background:var(--bar-track);border-radius:99px;overflow:hidden}
.lat .fl{height:100%;background:var(--bar);border-radius:99px}
@media(max-width:620px){.meter .t{display:none}}
.thin{display:flex;gap:2px;height:10px;border-radius:99px;overflow:hidden;margin:6px 0 2px}
/* queue */
.toolbar{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:12px}
.toolbar input,.toolbar select{font:inherit;font-size:13px;color:var(--ink);background:var(--surface);border:1px solid var(--line);
border-radius:8px;padding:6px 10px;min-width:0}
.toolbar input{flex:1 1 220px}
.toolbar input:focus,.toolbar select:focus,.btn:focus-visible,.tabs button:focus-visible{outline:2px solid var(--bar);outline-offset:1px}
.tabs{display:inline-flex;border:1px solid var(--line);border-radius:8px;overflow:hidden}
.tabs button{font:inherit;font-size:12.5px;border:0;background:var(--surface);color:var(--ink-2);padding:6px 12px;cursor:pointer}
.tabs button+button{border-left:1px solid var(--line)}
.tabs button[aria-pressed="true"]{background:var(--surface-2);color:var(--ink);font-weight:600}
.count{color:var(--ink-2);font-size:12.5px;margin-left:auto}
.pill{display:inline-flex;align-items:center;gap:6px;padding:2px 9px 2px 7px;border-radius:99px;font-size:12px;font-weight:600;white-space:nowrap}
.pill i{width:7px;height:7px;border-radius:99px;display:inline-block}
.pill.BLOCK{background:var(--bad-bg);color:var(--bad-ink)}.pill.BLOCK i{background:var(--bad)}
.pill.REVIEW{background:var(--warn-bg);color:var(--warn-ink)}.pill.REVIEW i{background:var(--warn)}
.pill.PASS{background:var(--good-bg);color:var(--good-ink)}.pill.PASS i{background:var(--good)}
.vl{display:grid;gap:5px}
.vi{display:flex;gap:8px;align-items:baseline;min-width:0;flex-wrap:wrap}
.pid{font-size:11.5px;font-weight:600;background:var(--surface-2);border:1px solid var(--line);border-radius:6px;padding:0 6px;white-space:nowrap}
.det{font-size:11px;color:var(--ink-3);white-space:nowrap}
.ev{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12px;color:var(--ink-2);overflow-wrap:anywhere}
#q td:first-child{white-space:nowrap}
.more{display:flex;justify-content:center;margin-top:14px}
.empty{color:var(--ink-2);text-align:center;padding:28px}
footer{margin-top:22px;color:var(--ink-3);font-size:12px;line-height:1.6}
/* tooltip */
#tip{position:fixed;pointer-events:none;z-index:10;background:var(--ink);color:var(--surface);font-size:12px;padding:6px 9px;
border-radius:6px;opacity:0;transition:opacity .08s;max-width:260px}
#tip b{font-weight:600}
@media print{.btn,.toolbar,.more{display:none}body{background:#fff}.card{box-shadow:none;break-inside:avoid}}
"""

_JS = r"""
const D = __DATA__;
const $ = s => document.querySelector(s);
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
// theme toggle
const root = document.documentElement;
function curTheme(){ return root.dataset.theme || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'); }
function setLbl(){ $('#theme').textContent = curTheme() === 'dark' ? 'Light mode' : 'Dark mode'; }
try { const t = localStorage.getItem('vg-theme'); if (t) root.dataset.theme = t; } catch (e) {}
setLbl();
$('#theme').onclick = () => { const t = curTheme() === 'dark' ? 'light' : 'dark'; root.dataset.theme = t;
  try { localStorage.setItem('vg-theme', t); } catch (e) {} setLbl(); };
// tooltips
const tip = $('#tip');
document.addEventListener('mousemove', e => {
  const el = e.target.closest('[data-tip]');
  if (!el) { tip.style.opacity = 0; return; }
  tip.innerHTML = el.dataset.tip; tip.style.opacity = 1;
  const w = tip.offsetWidth, x = Math.min(e.clientX + 14, innerWidth - w - 8);
  tip.style.left = x + 'px'; tip.style.top = (e.clientY + 16) + 'px';
});
// segment labels: print only when the label fits inside its block
function fitSeg(){ document.querySelectorAll('.seg>div').forEach(b => { b.textContent = b.dataset.l || '';
  if (b.scrollWidth > b.clientWidth) b.textContent = ''; }); }
fitSeg(); addEventListener('resize', fitSeg);
// review queue
const PAGE = 50; let shown = PAGE, dec = '';
function rows(){
  const f = $('#pf').value, q = $('#qs').value.trim().toLowerCase();
  return D.queue.filter(r => (!dec || r.d === dec) && (!f || r.v.some(v => v[0] === f)) &&
    (!q || r.id.toLowerCase().includes(q) || r.agent.toLowerCase().includes(q) ||
     r.v.some(v => (v[0] + ' ' + v[2]).toLowerCase().includes(q))));
}
function draw(){
  const all = rows(), list = all.slice(0, shown);
  $('#count').textContent = `Showing ${list.length.toLocaleString()} of ${all.length.toLocaleString()}`;
  $('#q').innerHTML = list.length ? list.map(r =>
    `<tr><td class="mono">${esc(r.id)}</td><td>${esc(r.agent)}</td>` +
    `<td><span class="pill ${r.d}"><i></i>${r.d === 'BLOCK' ? 'Block' : 'Review'}</span></td><td><div class="vl">` +
    r.v.map(v => `<div class="vi"><span class="pid" title="${esc(D.names[v[0]] || '')}">${esc(v[0])}</span>` +
      `<span class="det">${esc(v[1])}</span><span class="ev">${esc(v[2])}</span></div>`).join('') +
    `</div></td></tr>`).join('')
    : `<tr><td colspan="4" class="empty">No flagged calls match these filters.</td></tr>`;
  $('#more').style.display = all.length > shown ? '' : 'none';
}
document.querySelectorAll('.tabs button').forEach(b => b.onclick = () => {
  document.querySelectorAll('.tabs button').forEach(x => x.setAttribute('aria-pressed', x === b));
  dec = b.dataset.d; shown = PAGE; draw(); });
$('#pf').onchange = () => { shown = PAGE; draw(); };
$('#qs').oninput = () => { shown = PAGE; draw(); };
$('#more').onclick = () => { shown += PAGE; draw(); };
draw();
"""

_ICON_OK = ('<svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 6.2l2.3 2.3 4.7-5" '
            'fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>')
_ICON_NO = ('<svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path d="M3.5 3.5l5 5M8.5 3.5l-5 5" '
            'fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>')
_ICON_INFO = ('<svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><circle cx="6" cy="6" r="1.6" '
              'fill="currentColor"/></svg>')
_LOGO = ('<svg width="22" height="22" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.5l7.5 3v6c0 4.6-3.2 8.4-7.5 '
         '10-4.3-1.6-7.5-5.4-7.5-10v-6z" fill="none" stroke="#fff" stroke-width="1.8" stroke-linejoin="round"/>'
         '<path d="M8.5 12.2l2.4 2.4 4.6-5" fill="none" stroke="#fff" stroke-width="1.8" stroke-linecap="round" '
         'stroke-linejoin="round"/></svg>')

_DECISION_LABEL = {"PASS": "Pass", "REVIEW": "Review", "BLOCK": "Block"}
_DETECTOR_LABEL = {"rule": "Rules", "ml": "ML model", "rule+ml": "Rule + ML corroborated"}


def _e(x: Any) -> str:
    return html.escape(str(x), quote=True)


def _pretty(name: str) -> str:
    return name.replace("_", " ").capitalize().replace("Ai ", "AI ").replace("Otp", "OTP")


def _pct(n: float, total: float) -> str:
    return f"{(100 * n / total):.1f}%" if total else "0%"


def _check(ok: bool | None, label: str, sub: str, val: str) -> str:
    cls, icon = ("info", _ICON_INFO) if ok is None else (("ok", _ICON_OK) if ok else ("no", _ICON_NO))
    return (f'<div class="check"><span class="ic {cls}"><span class="{cls}">{icon}</span></span>'
            f'<span class="txt">{_e(label)}<small>{_e(sub)}</small></span><span class="val">{_e(val)}</span></div>')


def render(out_path: str | Path, *, results: list[dict[str, Any]], ops: dict[str, Any],
           evaluation: dict[str, Any] | None, perf: dict[str, Any], run: dict[str, Any],
           policies: PolicySet) -> Path:
    names = {pid: _pretty(policies[pid].name) for pid in policies.ids()}
    sev = {pid: policies[pid].severity.value for pid in policies.ids()}
    d = ops["decisions"]
    total = len(results)
    stats = run.get("stats", {})
    lat = perf.get("latency", {}) or {}
    cps = perf.get("calls_per_sec", 0) or 0

    # ---- header chips
    chips = [("Policy set", policies.version), ("Workers", run.get("workers", 1))]
    if run.get("seed") is not None:
        chips.append(("Seed", run["seed"]))
    if run.get("generated_at"):
        chips.append(("Generated", run["generated_at"]))
    chip_html = "".join(f'<span class="chip">{_e(k)} <b>{_e(v)}</b></span>' for k, v in chips)

    # ---- verdict: hero + tall segmented bar
    order = ["PASS", "REVIEW", "BLOCK"]
    seg = ""
    for k in order:
        n = d.get(k, 0)
        if not n:
            continue
        share = n / total if total else 0
        lbl = _pct(n, total) if share >= 0.03 else ""
        seg += (f'<div class="{k}" style="flex:{n} 1 0" data-tip="{_e(f"<b>{_DECISION_LABEL[k]}</b><br>{n:,} calls · {_pct(n, total)}")}" aria-label="{_DECISION_LABEL[k]} {n:,} calls" data-l="{lbl}">{lbl}</div>')
    legend = "".join(
        f'<span><i class="sw" style="background:var(--{c})"></i>{_DECISION_LABEL[k]} <b>{d.get(k, 0):,}</b></span>'
        for k, c in zip(order, ["good", "warn", "bad"]))
    flagged = d.get("BLOCK", 0) + d.get("REVIEW", 0)

    # ---- KPI tiles
    integrity_ok = bool(stats.get("conservation_holds", True)) and stats.get("rerun_audited", 0) == 0 \
        and stats.get("duplicate_call_ids_in_results", 0) == 0
    kpis = []
    if evaluation:
        m = evaluation["micro"]
        kpis.append(("Detection F1 (micro)", f"{m['f1']:.3f}", f"Precision {m['precision']:.3f} · Recall {m['recall']:.3f}"))
        kpis.append(("Macro F1", f"{evaluation['macro_f1']:.3f}", f"Averaged over {len(names)} policies"))
    kpis.append(("Flagged for action", _pct(flagged, total), f"{flagged:,} of {total:,} calls"))
    if cps:
        daily = perf.get("projected_daily_capacity") or int(cps * 86400)
        kpis.append(("Throughput", f"{cps:,.0f}/s", f"≈{daily / 1e6:,.0f}M calls/day · target 100K"))
    if lat.get("p99_ms") is not None:
        kpis.append(("Latency p99", f"{lat['p99_ms']:.2f} ms", f"p50 {lat.get('p50_ms', 0):.2f} ms per call"))
    kpi_html = "".join(f'<div class="card kpi"><div class="l">{_e(l)}</div><div class="v">{_e(v)}</div>'
                       f'<div class="s">{_e(s)}</div></div>' for l, v, s in kpis[:5])

    # ---- violations by policy (single series, sorted desc)
    vbp = ops["violations_by_policy"]
    vmax = max(vbp.values(), default=0) or 1
    bars = ""
    for pid, n in sorted(vbp.items(), key=lambda kv: (-kv[1], kv[0])):
        w = 100 * n / vmax
        s = sev.get(pid, "low")
        tip = _e(f"<b>{_e(pid)} {_e(names.get(pid, ''))}</b><br>{n:,} violations · severity {_e(s)}")
        bars += (f'<div class="brow" data-tip="{tip}"><div class="blabel"><span class="id mono">{_e(pid)}</span>'
                 f'<span class="nm">{_e(names.get(pid, pid))}</span><span class="sev {s}"><i></i>{_e(s)}</span></div>'
                 f'<div class="btrack"><div class="bw" style="width:{w:.2f}%"><div class="bfill"></div></div>'
                 f'<span class="bval">{n:,}</span></div></div>')
    if not bars:
        bars = '<p class="empty">No violations found.</p>'

    # ---- detection quality table
    quality = ""
    if evaluation:
        rows = ""
        for pid, m in evaluation["per_policy"].items():
            low = m["recall"] < 0.9
            flag = '<span class="flag">below 0.90</span>' if low else ""
            rows += (f'<tr><td><span class="mono" style="color:var(--ink-3)">{_e(pid)}</span>&nbsp; '
                     f'{_e(names.get(pid, ""))}{flag}</td><td class="n">{m["precision"]:.3f}</td>'
                     f'<td class="n"><div class="meter{" low" if low else ""}"><span>{m["recall"]:.3f}</span>'
                     f'<span class="t"><span class="f" style="width:{100 * m["recall"]:.1f}%;display:block"></span>'
                     f'</span></div></td><td class="n">{m["f1"]:.3f}</td><td class="n">{m["support"]:,}</td></tr>')
        quality = f"""<div class="card"><h2>Detection quality</h2>
<p class="hint">Scored against planted ground truth on a held-out synthetic set.</p>
<div class="scroll"><table><thead><tr><th>Policy</th><th class="n">Precision</th><th class="n">Recall</th>
<th class="n">F1</th><th class="n">Cases</th></tr></thead><tbody>{rows}</tbody></table></div></div>"""

    # ---- detector mix (thin segmented bar, 3 categorical slots)
    det = ops["violations_by_detector"]
    det_total = sum(det.values()) or 1
    det_keys = [k for k in ["rule", "ml", "rule+ml"] if k in det] + sorted(k for k in det if k not in _DETECTOR_LABEL)
    det_bar = "".join(
        f'<div style="flex:{det[k]} 1 0;background:var(--s{min(i + 1, 3)})" data-tip="'
        f'{_e(f"<b>{_e(_DETECTOR_LABEL.get(k, k))}</b><br>{det[k]:,} violations · {_pct(det[k], det_total)}")}"></div>'
        for i, k in enumerate(det_keys))
    det_rows = "".join(
        f'<div class="check"><i class="sw" style="background:var(--s{min(i + 1, 3)})"></i><span class="txt">'
        f'{_e(_DETECTOR_LABEL.get(k, k))}</span><span class="val">{det[k]:,} &middot; {_pct(det[k], det_total)}</span></div>'
        for i, k in enumerate(det_keys))

    # ---- agents (rate on a fixed 0-100% scale)
    agent_rows = ""
    for a, s in ops["per_agent"].items():
        tip = _e(f"<b>{_e(a)}</b><br>{s['flagged']:,} of {s['calls']:,} calls flagged")
        agent_rows += (f'<div class="brow" style="grid-template-columns:minmax(0,90px) minmax(0,1fr)" '
                       f'data-tip="{tip}">'
                       f'<div class="blabel"><span class="nm mono">{_e(a)}</span></div><div class="btrack">'
                       f'<div class="bw" style="width:{100 * s["flag_rate"]:.1f}%"><div class="bfill"></div></div>'
                       f'<span class="bval">{s["flag_rate"]:.1%}</span></div></div>')

    # ---- integrity checks
    checks = []
    if "conservation_holds" in stats:
        checks.append(_check(bool(stats["conservation_holds"]), "Every input line accounted for",
                             "audited + dead-lettered + duplicates = input", f'{stats.get("input_lines", 0):,} lines'))
    if "rerun_audited" in stats:
        checks.append(_check(stats["rerun_audited"] == 0, "Idempotent re-run",
                             "second run on the same input audits nothing", f'{stats["rerun_audited"]} re-audited'))
    if "duplicate_call_ids_in_results" in stats:
        checks.append(_check(stats["duplicate_call_ids_in_results"] == 0, "Exactly-once results",
                             "no call_id appears twice", f'{stats["duplicate_call_ids_in_results"]} duplicates'))
    checks.append(_check(None, "Malformed records quarantined", "sent to dlq.jsonl, not dropped",
                         f'{stats.get("dead_lettered", 0)}'))
    checks.append(_check(None, "Duplicate inputs skipped", "same call_id seen earlier in the stream",
                         f'{stats.get("duplicates_skipped", 0)}'))
    if stats.get("torn_lines_repaired"):
        checks.append(_check(None, "Torn lines repaired", "partial writes from a crash", f'{stats["torn_lines_repaired"]}'))

    lat_html = ""
    lat_keys = [(k, lat[f"{k}_ms"]) for k in ("p50", "p95", "p99", "max") if lat.get(f"{k}_ms") is not None]
    if lat_keys:
        lmax = max(v for _, v in lat_keys) or 1
        lat_html = '<h2 style="margin-top:18px">Latency per call</h2><div class="lat">' + "".join(
            f'<div class="r"><span>{k}</span><div class="tr"><div class="fl" style="width:{100 * v / lmax:.1f}%"></div>'
            f'</div><span class="num" style="text-align:right">{v:.2f} ms</span></div>' for k, v in lat_keys) + "</div>"

    # ---- review queue data
    queue = [r for r in results if r["decision"] != "PASS"]
    queue.sort(key=lambda r: (r["decision"] != "BLOCK", r["call_id"]))
    queue_data = [{"id": r["call_id"], "agent": r["agent_id"], "d": r["decision"],
                   "v": [[v["policy_id"], v["detector"], v["evidence"]] for v in r["violations"]]}
                  for r in queue[:QUEUE_LIMIT]]
    opts = "".join(f'<option value="{_e(pid)}">{_e(pid)} · {_e(n)}</option>' for pid, n in names.items())
    data = json.dumps({"queue": queue_data, "names": names}).replace("</", "<\\/")
    q_note = (f"First {QUEUE_LIMIT:,} of {len(queue):,} flagged calls, blocks first."
              if len(queue) > QUEUE_LIMIT else f"All {len(queue):,} flagged calls, blocks first.")

    caveat = ("Detection scores come from synthetic calls with planted violations. Rule-based policies share "
              "vocabulary with the generator, so their perfect scores show correctness on known patterns; P07 "
              "(coercion, ML) is the true out-of-sample figure.") if evaluation else \
             "No ground truth was supplied for this input, so detection quality is not shown."

    doc = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>VoiceGuard Audit Report</title>
<style>{_CSS}</style></head><body><main>
<header class="top">
 <div class="brand"><div class="logo">{_LOGO}</div><div><h1>VoiceGuard</h1><p>AI voice agent safety audit</p></div></div>
 <div class="meta">{chip_html}<button class="btn" id="theme" type="button">Dark mode</button></div>
</header>

<section class="card" style="margin-top:0">
 <div class="verdict">
  <div class="hero"><div class="l">Calls audited</div><div class="v">{total:,}</div>
   <div class="s">{flagged:,} need action &middot; {d.get('BLOCK', 0):,} blocked</div></div>
  <div><h2>Decision split</h2><p class="hint" style="margin-bottom:10px">Every call gets exactly one decision.</p>
   <div class="seg" role="img" aria-label="Pass {d.get('PASS', 0):,}, review {d.get('REVIEW', 0):,}, block {d.get('BLOCK', 0):,}">{seg}</div>
   <div class="legend">{legend}</div>
   <div class="decide"><div><b>Pass</b>No policy breached.</div>
    <div><b>Review</b>Lower-severity or uncertain finding; a person checks it.</div>
    <div><b>Block</b>Critical or high-severity breach; pause the agent version.</div></div>
  </div>
 </div>
</section>

<section class="grid kpis">{kpi_html}</section>

<section class="grid {'cols-2' if quality else ''}">
 <div class="card"><h2>Violations by policy</h2>
  <p class="hint">Count of violations found, most frequent first. Severity is set in config/policies.json.</p>
  <div class="bars">{bars}</div></div>
 {quality}
</section>

<section class="grid cols-2">
 <div class="grid" style="align-content:start">
 <div class="card"><h2>How violations were caught</h2><p class="hint">Which detection layer produced each finding.</p>
  <div class="thin">{det_bar}</div><div class="checks" style="margin-top:8px">{det_rows}</div></div>
 <div class="card"><h2>Flag rate by agent version</h2><p class="hint">Share of each version's calls that were reviewed or blocked (0–100% scale).</p>
  <div class="bars">{agent_rows}</div></div>
 </div>
 <div class="card"><h2>Pipeline integrity</h2><p class="hint">Guarantees checked on this run.</p>
  <div class="checks">{''.join(checks)}</div>{lat_html}</div>
</section>

<section class="card">
 <h2>Review queue</h2><p class="hint">{_e(q_note)} Evidence is redacted: no run of 5+ digits is ever shown.</p>
 <div class="toolbar">
  <input id="qs" type="search" placeholder="Search call ID, agent, policy or evidence" aria-label="Search">
  <div class="tabs" role="group" aria-label="Decision"><button type="button" data-d="" aria-pressed="true">All</button><button type="button" data-d="BLOCK" aria-pressed="false">Block</button><button type="button" data-d="REVIEW" aria-pressed="false">Review</button></div>
  <select id="pf" aria-label="Policy"><option value="">All policies</option>{opts}</select>
  <span class="count" id="count"></span>
 </div>
 <div class="scroll"><table><thead><tr><th>Call</th><th>Agent</th><th>Decision</th><th>Violations &middot; detector &middot; evidence</th></tr></thead>
 <tbody id="q"></tbody></table></div>
 <div class="more"><button class="btn" id="more" type="button">Show 50 more</button></div>
</section>

<footer>{_e(caveat)}<br>Self-contained report: works offline, no external requests.</footer>
</main><div id="tip" role="tooltip"></div>
<script>{_JS.replace("__DATA__", data)}</script></body></html>"""
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(doc, encoding="utf-8")
    return p
