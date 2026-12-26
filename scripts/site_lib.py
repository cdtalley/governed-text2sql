"""Static-site helpers for the demo pages. Standard library only.

Used by scripts/build_site.py in each showcase repo. Every number on a page
comes from the repo's committed output (docs/*.json); nothing is typed in by hand
unless it is copied from the README, and then it is cross-checked in build_site.py.
"""

from __future__ import annotations

import html
import shutil
import struct
import zlib
from pathlib import Path

PORTFOLIO = "https://www.draketalley.ai"
AUTHOR = "Drake Talley"
esc = html.escape

CSS = """
:root{
  --bg:#05070c;--bg-2:#070b14;--card:#0a0f1a;--card-2:#0d1424;--border:#1a2236;--border-2:#243049;
  --fg:#e9eef8;--muted:#98a3ba;--soft:#c9d2e4;
  --accent:#6d9bff;--accent-d:#1548cf;--accent-dim:rgba(109,155,255,.14);
  --bad:#e0707a;--bad-dim:rgba(224,112,122,.14);
  --ok:#6cc59a;--ok-dim:rgba(108,197,154,.14);
  --warn:#d9a24b;--warn-dim:rgba(217,162,75,.14);
  --mono:"IBM Plex Mono",ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
  --sans:"IBM Plex Sans","Segoe UI",Helvetica,Arial,sans-serif;
}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%;scroll-behavior:smooth}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.55 var(--sans);overflow-x:hidden}
a{color:var(--accent)}a:hover{color:#fff}
code,pre,.mono{font-family:var(--mono)}
.wrap{max-width:1120px;margin:0 auto;padding:0 20px;width:100%}
nav{border-bottom:1px solid var(--border);background:rgba(5,7,12,.88);backdrop-filter:blur(8px);position:sticky;top:0;z-index:40}
nav .wrap{display:flex;gap:16px;align-items:center;justify-content:space-between;min-height:56px;font-size:14px;padding-top:8px;padding-bottom:8px}
nav .l{display:flex;gap:14px;flex-wrap:wrap;align-items:center}
nav a{color:var(--muted);text-decoration:none}nav a:hover{color:var(--fg)}
nav .brand{color:var(--fg);font-weight:600;letter-spacing:-.01em}
header.hero{padding:28px 0 18px;background:
  radial-gradient(900px 420px at 12% -10%, rgba(109,155,255,.10), transparent 55%),
  radial-gradient(700px 360px at 92% 0%, rgba(21,72,207,.08), transparent 50%),
  var(--bg)}
.kicker{font:12.5px/1.4 var(--mono);color:var(--accent);letter-spacing:.02em}
.hero-top{display:flex;gap:16px;align-items:flex-start;justify-content:space-between;flex-wrap:wrap;margin-bottom:18px}
.hero-copy{max-width:720px;min-width:0}
h1{font-size:clamp(26px,4.6vw,40px);line-height:1.15;margin:8px 0 10px;letter-spacing:-.025em;font-weight:600}
.lede{font-size:16.5px;color:var(--soft);max-width:700px;margin:0}
.btns{display:flex;gap:10px;flex-wrap:wrap;margin-top:14px}
.btn{display:inline-block;padding:9px 14px;border:1px solid var(--border);border-radius:8px;text-decoration:none;color:var(--fg);font-size:13.5px;background:var(--card);cursor:pointer;font-family:inherit}
.btn.p{background:var(--accent-d);border-color:var(--accent-d)}.btn:hover{border-color:var(--accent);color:#fff}
.btn:disabled{opacity:.45;cursor:not-allowed}
.btn.ghost{background:transparent}
.sim-badge{display:inline-flex;align-items:center;gap:8px;font:12px var(--mono);color:var(--warn);border:1px solid #3d3420;background:var(--warn-dim);padding:5px 10px;border-radius:999px;white-space:nowrap}
section{padding:34px 0;border-top:1px solid var(--border)}
h2{font-size:24px;margin:0 0 6px;letter-spacing:-.015em;font-weight:600}
h3{font-size:17px;margin:26px 0 8px;font-weight:600}
p{margin:10px 0}.sub{color:var(--muted);margin:0 0 18px;max-width:780px}
.pill{display:inline-block;font:12px var(--mono);padding:2px 9px;border:1px solid #2a3552;border-radius:999px;color:var(--warn);vertical-align:middle;margin-left:8px;white-space:nowrap}
.grid{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));margin:18px 0}
.stat{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:16px;min-width:0}
.stat .v{font-size:28px;font-weight:600;letter-spacing:-.02em;line-height:1.1;font-variant-numeric:tabular-nums}
.stat .k{color:var(--muted);font-size:13px;margin-top:6px}
.stat .s{font:11px var(--mono);color:var(--warn);margin-top:8px}
.meaning{margin:8px 0 0;color:var(--muted);font-size:12.5px;line-height:1.4;max-width:36em}
.metric .meaning,.live-chart .meaning{margin-top:6px;font-size:12px}
.story-beats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;margin:0 0 14px}
.beat{display:grid;grid-template-columns:28px minmax(0,1fr);gap:8px;align-items:start;border:1px solid var(--border);border-radius:10px;padding:10px;background:#070b14;min-width:0;transition:border-color .2s,background .2s}
.beat > div{min-width:0}
.beat .bn{display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;border-radius:50%;border:1px solid var(--border-2);font:11px var(--mono);color:var(--muted);flex-shrink:0}
.beat strong{display:block;font-size:13px;font-weight:600;line-height:1.3;overflow-wrap:anywhere;hyphens:auto}
.beat .id{display:block;font:10.5px/1.35 var(--mono);color:var(--accent);margin-top:3px;overflow-wrap:break-word;word-break:normal}
.beat .bd{font-size:12px;color:var(--muted);margin-top:3px;overflow-wrap:anywhere}
.beat.active{border-color:rgba(109,155,255,.7);background:var(--accent-dim)}
.beat.done{border-color:rgba(108,197,154,.45);background:var(--ok-dim)}
.beat.done .bn{color:var(--ok);border-color:rgba(108,197,154,.45)}
#run-demo{font-weight:600;min-width:140px}
.story-strip{margin:0 0 18px;border:1px solid var(--border);border-radius:12px;background:var(--card);padding:14px 16px;min-width:0}
.story-strip .strip-head{display:flex;flex-wrap:wrap;gap:8px 14px;align-items:baseline;justify-content:space-between;margin:0 0 12px}
.story-strip h2{font-size:15px;margin:0;font-weight:600;letter-spacing:-.01em}
.story-strip .strip-note{font:12px var(--mono);color:var(--warn);margin:0}
.story-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}
.story-cell{min-width:0;border-top:1px solid var(--border);padding-top:10px}
.story-cell .sc-k{font:11px var(--mono);color:var(--accent);text-transform:uppercase;letter-spacing:.04em;margin:0 0 6px}
.story-cell p{margin:0;font-size:13.5px;line-height:1.45;color:var(--soft);overflow-wrap:anywhere}
.story-roles{margin:12px 0 0;font-size:13px;color:var(--muted);overflow-wrap:anywhere}
.card{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:18px;margin:16px 0;min-width:0}
.card h3{margin-top:0}
.tbl-wrap{margin:16px 0}
.tbl-hint{display:none;font:12px var(--mono);color:var(--muted);margin:0 0 8px}
.tbl-frame{position:relative;border:1px solid var(--border);border-radius:10px;overflow:hidden;max-width:100%}
.tbl-frame::after{content:"";position:absolute;top:0;right:0;bottom:0;width:48px;pointer-events:none;border-radius:0 10px 10px 0;background:linear-gradient(to right,rgba(5,7,12,0),rgba(5,7,12,.72) 45%,#05070c);opacity:0;transition:opacity .15s;z-index:1}
.tbl-frame.has-overflow::after{opacity:1}
.tbl-frame.scrolled-end::after{opacity:0}
.tbl{overflow-x:auto;-webkit-overflow-scrolling:touch;border-radius:10px;max-width:100%}
table{border-collapse:collapse;width:100%;font-size:14px;min-width:480px}
.result-table table{min-width:0}
th,td{padding:9px 12px;text-align:left;border-bottom:1px solid var(--border);vertical-align:top;min-width:64px}
th{background:var(--card);color:var(--muted);font-weight:600;font-size:12px;text-transform:uppercase;letter-spacing:.04em}
tr:last-child td{border-bottom:0}td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
pre{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px 16px;overflow-x:auto;font-size:13px;line-height:1.55;margin:14px 0;max-width:100%}
code{font-size:.92em;background:#0d1424;padding:1px 5px;border-radius:4px;word-break:break-word}
pre code{background:none;padding:0;display:block;white-space:pre-wrap;overflow-wrap:anywhere;word-break:break-word}
figure{margin:18px 0}figcaption{color:var(--muted);font-size:13px;margin-top:8px}
svg{display:block;max-width:100%;height:auto}
.fig{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px;overflow:hidden}
.fig img{display:block;width:100%;height:auto;border-radius:6px;background:var(--card)}
.bars{margin:14px 0 4px}.br{display:grid;grid-template-columns:minmax(100px,240px) 1fr 76px;gap:12px;align-items:center;margin:9px 0}
.bl{font:13px var(--mono);color:#c9d2e4;overflow-wrap:anywhere}.bt{background:#0f1730;border-radius:5px;height:20px;overflow:hidden}.bf{height:100%;border-radius:5px;transition:width .45s ease}.bv{font:14px var(--mono);text-align:right;font-variant-numeric:tabular-nums}
.desk{display:block}.mob{display:none}
.two{display:grid;gap:18px;grid-template-columns:1fr 1fr}
ul.tight{padding-left:20px;margin:8px 0}ul.tight li{margin:5px 0}
footer{border-top:1px solid var(--border);padding:28px 0 44px;color:var(--muted);font-size:14px}

.console{border:1px solid var(--border);border-radius:14px;background:linear-gradient(180deg,rgba(13,20,36,.92),rgba(10,15,26,.98));overflow:hidden;box-shadow:0 0 0 1px rgba(109,155,255,.04)}
.console-bar{display:flex;gap:10px;align-items:center;justify-content:space-between;flex-wrap:wrap;padding:12px 14px;border-bottom:1px solid var(--border);background:rgba(7,11,20,.7)}
.modes{display:inline-flex;padding:3px;border:1px solid var(--border);border-radius:10px;background:#070b14;gap:2px}
.mode{border:0;background:transparent;color:var(--muted);font:13px/1 var(--sans);padding:9px 12px;border-radius:8px;cursor:pointer}
.mode[aria-pressed="true"]{background:var(--accent-dim);color:var(--fg);box-shadow:inset 0 0 0 1px rgba(109,155,255,.35)}
.console-body{display:grid;grid-template-columns:minmax(0,1.35fr) minmax(0,.9fr);gap:0}
.console-main,.console-side{min-width:0;padding:14px}
.console-main{border-right:1px solid var(--border)}
.console-side{background:rgba(5,7,12,.35)}
.panel-label{font:11px var(--mono);color:var(--muted);text-transform:uppercase;letter-spacing:.05em;margin:0 0 8px}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 12px}
.chip{border:1px solid var(--border);background:var(--card-2);color:var(--soft);border-radius:999px;padding:7px 11px;font:12.5px/1.3 var(--sans);cursor:pointer;text-align:left;max-width:100%}
.chip:hover,.chip[aria-pressed="true"]{border-color:rgba(109,155,255,.55);color:#fff;background:var(--accent-dim)}
.ask-row{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:8px;align-items:stretch;margin-bottom:12px}
select.case-pick,textarea.prompt{width:100%;max-width:100%;background:#0d1424;color:var(--fg);border:1px solid var(--border);border-radius:8px;padding:10px 12px;font:14px/1.4 var(--sans)}
textarea.prompt{min-height:74px;resize:vertical}
.pipeline{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:8px;margin:4px 0 14px}
.step{border:1px solid var(--border);border-radius:10px;padding:10px 8px;background:#070b14;min-width:0;transition:border-color .2s,background .2s,transform .2s}
.step .n{font:11px var(--mono);color:var(--muted);margin-bottom:4px}
.step .t{font-size:12.5px;font-weight:600;line-height:1.25;overflow-wrap:anywhere}
.step .d{font-size:11.5px;color:var(--muted);margin-top:4px;min-height:2.4em;overflow-wrap:anywhere}
.step.active{border-color:rgba(109,155,255,.7);background:var(--accent-dim);transform:translateY(-1px)}
.step.ok{border-color:rgba(108,197,154,.55);background:var(--ok-dim)}
.step.bad{border-color:rgba(224,112,122,.55);background:var(--bad-dim)}
.step.warn{border-color:rgba(217,162,75,.55);background:var(--warn-dim)}
.metrics{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:12px}
.metric{border:1px solid var(--border);border-radius:10px;padding:10px;background:var(--card);min-width:0}
.metric .mv{font:22px/1.1 var(--mono);font-variant-numeric:tabular-nums;letter-spacing:-.02em}
.metric .mk{font-size:12px;color:var(--muted);margin-top:4px;overflow-wrap:anywhere}
.live-chart{border:1px solid var(--border);border-radius:10px;padding:12px;background:var(--card);margin-bottom:12px}
.live-chart h4{margin:0 0 8px;font-size:13px;font-weight:600}
.compare{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:12px}
.compare .col{border:1px solid var(--border);border-radius:10px;padding:12px;background:#070b14;min-width:0}
.compare .col.before{border-color:rgba(224,112,122,.35)}
.compare .col.after{border-color:rgba(108,197,154,.35)}
.compare h4{margin:0 0 6px;font-size:13px}
.compare p{margin:0;font-size:13px;color:var(--soft);overflow-wrap:anywhere}
.out-grid{display:grid;grid-template-columns:minmax(0,1fr);gap:10px;min-width:0;max-width:100%}
.field{margin:0;min-width:0;max-width:100%}
.field .lbl{font:11px var(--mono);color:var(--muted);margin:0 0 6px;text-transform:uppercase;letter-spacing:.04em}
.field pre{margin:0;background:#070b14;max-width:100%;overflow-x:auto;-webkit-overflow-scrolling:touch}
.field pre code{display:block;white-space:pre-wrap;overflow-wrap:anywhere;word-break:break-word}
.meta{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 10px}
.tag{display:inline-block;font:12px var(--mono);padding:2px 8px;border:1px solid #2a3552;border-radius:6px;color:var(--muted)}
.tag.ok{color:var(--ok);border-color:#2a4d3d;background:var(--ok-dim)}
.tag.bad{color:var(--bad);border-color:#4d2a32;background:var(--bad-dim)}
.tag.warn{color:var(--warn);border-color:#4d3d2a;background:var(--warn-dim)}
.result-table{width:100%;min-width:0;font-size:13px}
.result-table table{min-width:280px}
.checks{display:grid;gap:6px}
.check{display:grid;grid-template-columns:18px minmax(0,1fr);gap:8px;align-items:start;font-size:13px;color:var(--soft)}
.check .dot{width:10px;height:10px;border-radius:50%;margin-top:5px;background:#2a3552}
.check.ok .dot{background:var(--ok)}
.check.bad .dot{background:var(--bad)}
.check.warn .dot{background:var(--warn)}
.progress{height:6px;border-radius:99px;background:#0f1730;overflow:hidden;margin:8px 0 0}
.progress > span{display:block;height:100%;width:0;background:var(--accent);transition:width .35s ease}
.build-note{font:12.5px/1.45 var(--sans);color:var(--muted);margin:10px 0 0}
.map-grid{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));margin-top:14px}
.map-item{border:1px solid var(--border);border-radius:10px;padding:14px;background:var(--card);min-width:0}
.map-item h3{margin:0 0 6px;font-size:15px}
.map-item p{margin:0;color:var(--muted);font-size:14px}

@media(max-width:1280px){
  .story-beats{grid-template-columns:repeat(2,minmax(0,1fr))}
}
@media(max-width:1000px){
  .story-grid{grid-template-columns:repeat(2,minmax(0,1fr))}
}
@media(max-width:900px){
  .console-body{grid-template-columns:1fr}
  .console-main{border-right:0;border-bottom:1px solid var(--border)}
  .pipeline{grid-template-columns:repeat(3,minmax(0,1fr))}
  .compare{grid-template-columns:1fr}
}
@media(max-width:700px){
  .story-grid{grid-template-columns:1fr}

  .grid{grid-template-columns:repeat(2,1fr);gap:10px}
  .stat{padding:12px}.stat .v{font-size:22px}
  .br{grid-template-columns:1fr 70px;gap:4px 10px}.bl{grid-column:1/-1}
  .desk{display:none}.mob{display:block}
  .two{grid-template-columns:1fr}
  header.hero{padding:20px 0 12px}
  nav .brand{display:none}
  h1{font-size:clamp(24px,7vw,32px)}
  h2{font-size:21px}
  .tbl-hint{display:block}
  .pipeline{grid-template-columns:repeat(2,minmax(0,1fr))}
  .metrics{grid-template-columns:1fr 1fr}
  .ask-row{grid-template-columns:1fr}
  .hero-top{margin-bottom:12px}
}
@media(max-width:420px){
  .modes{width:100%}
  .mode{flex:1;text-align:center;padding:9px 8px;font-size:12px}
  .metrics{grid-template-columns:1fr}
  .story-beats{grid-template-columns:1fr}
  .story-grid{grid-template-columns:1fr}
  .btns .btn{width:100%;text-align:center}
}
@media(prefers-reduced-motion:reduce){
  .bf,.progress > span,.step{transition:none}
}
"""

TBL_SCRIPT = """
(function(){
  function sync(frame){
    var el = frame.querySelector('.tbl');
    if(!el) return;
    var overflow = el.scrollWidth > el.clientWidth + 1;
    frame.classList.toggle('has-overflow', overflow);
    frame.classList.toggle('scrolled-end', !overflow || el.scrollLeft + el.clientWidth >= el.scrollWidth - 2);
  }
  function init(){
    document.querySelectorAll('.tbl-frame').forEach(function(frame){
      var el = frame.querySelector('.tbl');
      sync(frame);
      if(el) el.addEventListener('scroll', function(){ sync(frame); }, {passive:true});
    });
  }
  if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
  window.addEventListener('resize', function(){
    document.querySelectorAll('.tbl-frame').forEach(sync);
  });
})();
"""


def pill(text="Synthetic data"):
    return f'<span class="pill">{esc(text)}</span>'


def stat(value, label, source=None):
    s = f'<div class="s">{esc(source)}</div>' if source else ""
    return f'<div class="stat"><div class="v">{esc(str(value))}</div><div class="k">{label}</div>{s}</div>'


def stats(items, source=None):
    return '<div class="grid">' + "".join(stat(v, k, source) for v, k in items) + "</div>"


def table(headers, rows, numeric=()):
    th = "".join(
        f'<th class="{"n" if i in numeric else ""}">{h}</th>' for i, h in enumerate(headers)
    )
    body = ""
    for r in rows:
        body += (
            "<tr>"
            + "".join(
                f'<td class="{"n" if i in numeric else ""}">{c}</td>' for i, c in enumerate(r)
            )
            + "</tr>"
        )
    return (
        '<div class="tbl-wrap">'
        '<div class="tbl-hint">Swipe sideways to see more columns</div>'
        '<div class="tbl-frame">'
        f'<div class="tbl"><table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>'
        "</div></div>"
    )


def code(text):
    return f"<pre><code>{esc(text)}</code></pre>"


def fig_img(src, alt, caption=""):
    cap = f"<figcaption>{caption}</figcaption>" if caption else ""
    return f'<figure><div class="fig"><img src="{esc(src)}" alt="{esc(alt)}"></div>{cap}</figure>'


def hbar(items, vmax=None, title="", unit="", fmt="{:g}", label_w=None, width=None):
    """items: list of (label, value, color or None). Responsive HTML/CSS bars sized from the real values."""
    vmax = vmax or max(v for _, v, *_ in items) or 1
    rows = []
    for it in items:
        label, v = it[0], it[1]
        color = it[2] if len(it) > 2 and it[2] else "#6d9bff"
        pct = max(0.5, 100.0 * v / vmax)
        rows.append(
            f'<div class="br"><div class="bl">{esc(label)}</div>'
            f'<div class="bt"><div class="bf" style="width:{pct:.2f}%;background:{color}"></div></div>'
            f'<div class="bv">{esc(fmt.format(v))}{esc(unit)}</div></div>'
        )
    return f'<div class="bars" role="img" aria-label="{esc(title)}">' + "".join(rows) + "</div>"


def chart_card(title, svg, caption="", synthetic=False):
    cap = f'<p class="sub" style="margin:10px 0 0">{caption}</p>' if caption else ""
    tag = pill() if synthetic else ""
    return f'<div class="card"><h3>{title}{tag}</h3>{svg}{cap}</div>'


def flow(nodes, edges, cols=3, node_w=210, node_h=70, gx=56, gy=46, mobile_order=None):
    """nodes: {id: (label, sub, col, row)}; edges: [(a, b, label|None)].
    Returns two SVGs: a grid layout for wide screens and a vertical list for narrow ones."""

    def pos(c, r):
        return 12 + c * (node_w + gx), 12 + r * (node_h + gy)

    rows = max(n[3] for n in nodes.values()) + 1
    W = 24 + cols * node_w + (cols - 1) * gx
    H = 24 + rows * node_h + (rows - 1) * gy
    defs = '<defs><marker id="ah%s" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="#6d9bff"/></marker></defs>'

    def node_svg(x, y, label, sub, w=node_w, h=node_h):
        t = (
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="9" fill="#0a0f1a" stroke="#2a3552"/>'
            f'<text x="{x + w / 2}" y="{y + (28 if sub else h / 2 + 5)}" text-anchor="middle" fill="#e9eef8" font-size="15" font-weight="600" font-family="IBM Plex Sans,Segoe UI,sans-serif">{esc(label)}</text>'
        )
        if sub:
            t += f'<text x="{x + w / 2}" y="{y + 50}" text-anchor="middle" fill="#98a3ba" font-size="12.5" font-family="IBM Plex Sans,Segoe UI,sans-serif">{esc(sub)}</text>'
        return t

    def build(uid):
        parts = [
            f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Architecture diagram" xmlns="http://www.w3.org/2000/svg">',
            defs % uid,
        ]
        for a, b, lab in edges:
            na, nb = nodes[a], nodes[b]
            ax, ay = pos(na[2], na[3])
            bx, by = pos(nb[2], nb[3])
            if na[3] == nb[3]:
                if nb[2] > na[2]:
                    x1, x2 = ax + node_w, bx
                else:
                    x1, x2 = ax, bx + node_w
                y1 = y2 = ay + node_h / 2
                d = f"M{x1} {y1}L{x2 + (-3 if x2 > x1 else 3)} {y2}"
                lx, ly = (x1 + x2) / 2, y1 - 8
            elif na[2] == nb[2]:
                x1 = x2 = ax + node_w / 2
                if nb[3] > na[3]:
                    y1, y2 = ay + node_h, by
                else:
                    y1, y2 = ay, by + node_h
                d = f"M{x1} {y1}L{x2} {y2 + (-3 if y2 > y1 else 3)}"
                lx, ly = x1 + 8, (y1 + y2) / 2 + 4
            else:
                x1, y1 = ax + node_w / 2, ay + node_h
                x2, y2 = bx + node_w / 2, by
                if nb[3] < na[3]:
                    y1, y2 = ay, by + node_h
                ym = (y1 + y2) / 2
                d = f"M{x1} {y1}L{x1} {ym}L{x2} {ym}L{x2} {y2 + (-3 if y2 > y1 else 3)}"
                lx, ly = (x1 + x2) / 2, ym - 6
            parts.append(
                f'<path d="{d}" fill="none" stroke="#6d9bff" stroke-width="1.6" marker-end="url(#ah{uid})"/>'
            )
            if lab:
                parts.append(
                    f'<text x="{lx}" y="{ly}" text-anchor="middle" fill="#98a3ba" font-size="12" font-family="IBM Plex Sans,Segoe UI,sans-serif">{esc(lab)}</text>'
                )
        for _nid, (label, sub, c, r) in nodes.items():
            x, y = pos(c, r)
            parts.append(node_svg(x, y, label, sub))
        parts.append("</svg>")
        return "".join(parts)

    order = mobile_order or sorted(nodes, key=lambda k: (nodes[k][3], nodes[k][2]))
    mw, mh, mg = 330, 62, 30
    MH = 24 + len(order) * mh + (len(order) - 1) * mg
    mp = [
        f'<svg viewBox="0 0 {mw + 24} {MH}" role="img" aria-label="Architecture diagram (stacked)" xmlns="http://www.w3.org/2000/svg">',
        defs % "m",
    ]
    for i, nid in enumerate(order):
        y = 12 + i * (mh + mg)
        label, sub = nodes[nid][0], nodes[nid][1]
        if i:
            mp.append(
                f'<path d="M{12 + mw / 2} {y - mg}L{12 + mw / 2} {y - 3}" stroke="#6d9bff" stroke-width="1.6" marker-end="url(#ahm)"/>'
            )
        mp.append(
            node_svg(12, y, label, sub, mw, mh)
            .replace('y="%s"' % (y + 28), 'y="%s"' % (y + 25))
            .replace('y="%s"' % (y + 50), 'y="%s"' % (y + 45))
        )
    mp.append("</svg>")
    return f'<div class="fig"><div class="desk">{build("d")}</div><div class="mob">{"".join(mp)}</div></div>'


OG_BASE = "https://governed-text2sql.vercel.app"

FONT_LINKS = (
    '<link rel="preconnect" href="https://fonts.googleapis.com">'
    '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
    '<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&family=IBM+Plex+Sans:wght@400;500;600&display=swap" rel="stylesheet">'
)


def page(
    *,
    repo,
    title,
    tagline,
    lede,
    sections,
    desc,
    kicker=None,
    extra_links=(),
    extra_head="",
    extra_body="",
    nav_extra=(),
    hero_html="",
):
    gh = f"https://github.com/cdtalley/{repo}"
    links = "".join(f'<a class="btn" href="{esc(u)}">{esc(t)}</a>' for t, u in extra_links)
    nav = "".join(f'<a href="{esc(u)}">{esc(t)}</a>' for t, u in nav_extra)
    if hero_html:
        hero = hero_html
    else:
        hero = f"""<div class="wrap">
<div class="kicker">{esc(kicker or repo)}</div>
<h1>{esc(tagline)}</h1>
<p class="lede">{lede}</p>
<div class="btns"><a class="btn p" href="{gh}">View source on GitHub</a><a class="btn" href="{PORTFOLIO}">More work: draketalley.ai</a>{links}</div>
</div>"""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)} | {AUTHOR}</title>
<meta name="description" content="{esc(desc)}">
<meta name="theme-color" content="#05070c">
<meta property="og:title" content="{esc(title)}"><meta property="og:description" content="{esc(desc)}">
<meta property="og:type" content="website"><meta property="og:url" content="{OG_BASE}/">
<meta property="og:image" content="{OG_BASE}/og.png"><meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image"><meta name="twitter:title" content="{esc(title)}"><meta name="twitter:description" content="{esc(desc)}"><meta name="twitter:image" content="{OG_BASE}/og.png">
<link rel="canonical" href="{OG_BASE}/">
<link rel="icon" href="/favicon.ico" sizes="any">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
{FONT_LINKS}
<style>{CSS}</style>{extra_head}</head>
<body>
<nav><div class="wrap"><a class="brand" href="{PORTFOLIO}">{AUTHOR}</a>
<div class="l"><a href="#demo">Demo</a><a href="#chinook">Chinook</a><a href="#results">Synthetic</a>{nav}<a href="#run">Reproduce</a><a href="{gh}">GitHub</a><a href="{PORTFOLIO}">draketalley.ai</a></div></div></nav>
<header class="hero" id="demo">{hero}</header>
<main><div class="wrap">
{sections}
</div></main>
<footer><div class="wrap">Built by {AUTHOR}. Results on this page come from running the code in
<a href="{gh}">{repo}</a> on the public <strong>Chinook SQLite</strong> benchmark and the bundled
<strong>synthetic</strong> demo; no client data is involved.
&middot; <a href="{PORTFOLIO}">draketalley.ai</a></div></footer>
<script>{TBL_SCRIPT}</script>
{extra_body}
</body></html>"""


def section(id_, heading, body, sub="", synthetic=False, pill_text=None):
    if pill_text is not None:
        p = pill(pill_text)
    elif synthetic:
        p = pill()
    else:
        p = ""
    s = f'<p class="sub">{sub}</p>' if sub else ""
    return f'<section id="{id_}"><h2>{heading}{p}</h2>{s}{body}</section>'


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + tag
        + data
        + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    )


def _solid_png(size: int, rgba: tuple[int, int, int, int]) -> bytes:
    r, g, b, a = rgba
    raw = b""
    row = bytes([0]) + bytes([r, g, b, a]) * size
    raw = row * size
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
        + _png_chunk(b"IDAT", zlib.compress(raw, 9))
        + _png_chunk(b"IEND", b"")
    )


def _ico_from_png(png: bytes) -> bytes:
    return (
        struct.pack("<HHH", 0, 1, 1)
        + struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(png), 22)
        + png
    )


def make_favicon_bytes() -> tuple[bytes, bytes]:
    """Return (favicon.ico bytes, favicon.svg text bytes) matching the dark theme."""
    svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">
<rect width="32" height="32" rx="7" fill="#0a0f1a"/>
<rect x="3" y="3" width="26" height="26" rx="5" fill="none" stroke="#1a2236" stroke-width="2"/>
<path d="M8 22V10h4.2c2.8 0 4.5 1.5 4.5 3.7 0 1.5-.8 2.7-2.2 3.3L18.8 22h-3.1l-3.7-4.6H11V22H8zm3-7.2h1.1c1.2 0 1.9-.6 1.9-1.5s-.7-1.5-1.9-1.5H11v3z" fill="#6d9bff"/>
<rect x="20" y="10" width="4" height="12" rx="1" fill="#6cc59a"/>
</svg>
"""
    png = _solid_png(32, (109, 155, 255, 255))
    return _ico_from_png(png), svg.encode("utf-8")


def write_site(out: Path, html_text: str, copy=(), extra_files=()):
    out.mkdir(parents=True, exist_ok=True)
    og = Path(__file__).resolve().parent.parent / "docs" / "og.png"
    if og.exists():
        shutil.copy(og, out / "og.png")
    (out / "index.html").write_text(html_text, encoding="utf-8")
    (out / "img").mkdir(exist_ok=True)
    for src in copy:
        shutil.copy(src, out / "img" / Path(src).name)
    ico, svg = make_favicon_bytes()
    (out / "favicon.ico").write_bytes(ico)
    (out / "favicon.svg").write_bytes(svg)
    for name, data in extra_files:
        path = out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, bytes):
            path.write_bytes(data)
        else:
            path.write_text(data, encoding="utf-8")
