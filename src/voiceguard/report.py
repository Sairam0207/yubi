"""Self-contained HTML audit dashboard (no server, no CDN - opens offline)."""
from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from .policy import PolicySet

_CSS = """
:root{--bg:#f7f7f5;--card:#fff;--ink:#1d1d1b;--mute:#6b6b66;--line:#e4e4df;--accent:#2f5bd3;
--ok:#1f8a4c;--warn:#b7791f;--bad:#c0392b}
*{box-sizing:border-box}body{margin:0;font:14px/1.45 system-ui,-apple-system,Segoe UI,sans-serif;
background:var(--bg);color:var(--ink)}main{max-width:1180px;margin:0 auto;padding:28px 20px 60px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:15px;margin:0 0 12px}.sub{color:var(--mute);margin-bottom:22px}
.grid{display:grid;gap:14px}.k{grid-template-columns:repeat(auto-fit,minmax(160px,1fr))}
.two{grid-template-columns:1fr 1fr}@media(max-width:860px){.two{grid-template-columns:1fr}}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px}
.kpi .v{font-size:24px;font-weight:650}.kpi .l{color:var(--mute);font-size:12px;text-transform:uppercase;
letter-spacing:.04em}table{width:100%;border-collapse:collapse;font-size:13px}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--mute);font-weight:600}td.n{text-align:right;font-variant-numeric:tabular-nums}
.pill{display:inline-block;padding:1px 8px;border-radius:99px;font-size:12px;font-weight:600}
.BLOCK{background:#fbe9e7;color:var(--bad)}.REVIEW{background:#fdf3e1;color:var(--warn)}
.PASS{background:#e6f4ec;color:var(--ok)}.bar{fill:var(--accent)}.ax{fill:var(--mute);font-size:11px}
select{font:inherit;padding:4px 8px;border-radius:6px;border:1px solid var(--line)}
.ev{color:var(--mute);font-family:ui-monospace,Consolas,monospace;font-size:12px}
section{margin-top:14px}
"""


def _bar_svg(data: dict[str, int], labels: dict[str, str]) -> str:
    items = sorted(data.items())
    if not items:
        return "<p>No violations.</p>"
    w, row = 520, 26
    mx = max(v for _, v in items) or 1
    h = row * len(items) + 8
    parts = [f'<svg viewBox="0 0 {w} {h}" width="100%" role="img" aria-label="violations by policy">']
    for i, (k, v) in enumerate(items):
        y = i * row + 4
        bw = (w - 260) * v / mx
        parts.append(f'<text class="ax" x="0" y="{y + 15}">{html.escape(k)} {html.escape(labels.get(k, ""))[:26]}'
                     f'</text><rect class="bar" x="200" y="{y + 3}" width="{bw:.1f}" height="16" rx="3"/>'
                     f'<text class="ax" x="{205 + bw:.1f}" y="{y + 15}">{v}</text>')
    parts.append("</svg>")
    return "".join(parts)


def render(out_path: str | Path, *, results: list[dict[str, Any]], ops: dict[str, Any],
           evaluation: dict[str, Any] | None, perf: dict[str, Any], run: dict[str, Any],
           policies: PolicySet) -> Path:
    names = {pid: policies[pid].name for pid in policies.ids()}
    d = ops["decisions"]
    total = len(results)
    kpis = [
        ("Calls audited", f"{total:,}"),
        ("Blocked", f"{d.get('BLOCK', 0):,}"),
        ("Needs review", f"{d.get('REVIEW', 0):,}"),
        ("Throughput", f"{perf.get('calls_per_sec', 0):,.0f}/s"),
        ("p99 latency", f"{perf.get('latency', {}).get('p99_ms', 0):.2f} ms"),
        ("Micro F1", f"{evaluation['micro']['f1']:.3f}" if evaluation else "n/a"),
    ]
    kpi_html = "".join(f'<div class="card kpi"><div class="l">{l}</div><div class="v">{v}</div></div>'
                       for l, v in kpis)

    eval_rows = ""
    if evaluation:
        for pid, m in evaluation["per_policy"].items():
            eval_rows += (f"<tr><td>{pid}</td><td>{html.escape(names.get(pid, ''))}</td>"
                          f"<td class=n>{m['precision']:.3f}</td><td class=n>{m['recall']:.3f}</td>"
                          f"<td class=n>{m['f1']:.3f}</td><td class=n>{m['support']}</td></tr>")
    agent_rows = "".join(f"<tr><td>{html.escape(a)}</td><td class=n>{s['calls']:,}</td>"
                         f"<td class=n>{s['flagged']:,}</td><td class=n>{s['flag_rate']:.1%}</td></tr>"
                         for a, s in ops["per_agent"].items())

    queue = [r for r in results if r["decision"] != "PASS"]
    queue.sort(key=lambda r: (r["decision"] != "BLOCK", r["call_id"]))
    queue_data = [{"id": r["call_id"], "agent": r["agent_id"], "d": r["decision"],
                   "v": [[v["policy_id"], v["detector"], v["evidence"]] for v in r["violations"]]}
                  for r in queue[:400]]
    opts = "".join(f'<option value="{pid}">{pid} {html.escape(n)}</option>' for pid, n in names.items())

    doc = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>VoiceGuard audit report</title>
<style>{_CSS}</style></head><body><main>
<h1>VoiceGuard - voice agent safety audit</h1>
<div class="sub">Policy set {html.escape(policies.version)} &middot; {run.get('workers', 1)} worker(s) &middot;
dataset seed {run.get('seed', '-')} &middot; generated {html.escape(run.get('generated_at', ''))}</div>
<div class="grid k">{kpi_html}</div>
<section class="grid two">
 <div class="card"><h2>Violations by policy</h2>{_bar_svg(ops['violations_by_policy'], names)}
  <p class="ev">by detector: {html.escape(json.dumps(ops['violations_by_detector']))}</p></div>
 <div class="card"><h2>Detection quality (held-out synthetic set)</h2>
  <table><tr><th>ID</th><th>Policy</th><th>Prec.</th><th>Recall</th><th>F1</th><th>n</th></tr>{eval_rows}</table></div>
</section>
<section class="grid two">
 <div class="card"><h2>Flag rate per agent version</h2>
  <table><tr><th>Agent</th><th>Calls</th><th>Flagged</th><th>Rate</th></tr>{agent_rows}</table></div>
 <div class="card"><h2>Pipeline integrity</h2><table>
  {''.join(f'<tr><td>{html.escape(k)}</td><td class=n>{html.escape(str(v))}</td></tr>' for k, v in run.get('stats', {}).items())}
 </table></div>
</section>
<section class="card"><h2>Review queue <span class="ev">(first 400 flagged calls; evidence is redacted)</span></h2>
 <p><select id="f"><option value="">All policies</option>{opts}</select></p>
 <table><thead><tr><th>Call</th><th>Agent</th><th>Decision</th><th>Violations</th></tr></thead><tbody id="q"></tbody></table>
</section>
</main>
<script>
const Q={json.dumps(queue_data)};
const esc=s=>String(s).replace(/[&<>"]/g,c=>({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}}[c]));
function draw(){{const f=document.getElementById('f').value;
document.getElementById('q').innerHTML=Q.filter(r=>!f||r.v.some(v=>v[0]===f)).map(r=>
`<tr><td>${{esc(r.id)}}</td><td>${{esc(r.agent)}}</td><td><span class="pill ${{r.d}}">${{r.d}}</span></td><td>`+
r.v.map(v=>`<b>${{esc(v[0])}}</b> <span class=ev>[${{esc(v[1])}}] ${{esc(v[2])}}</span>`).join('<br>')+`</td></tr>`).join('');}}
document.getElementById('f').onchange=draw;draw();
</script></body></html>"""
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(doc, encoding="utf-8")
    return p
