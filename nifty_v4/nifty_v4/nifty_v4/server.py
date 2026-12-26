"""SECTION 19/26 - Web dashboard + JSON API (also the backend for the mobile app).

Screens (tabs): Home, Active Trade, Journal, Analytics.  Zero dependencies (stdlib http.server).
  GET /              single-page dashboard (mobile friendly)
  GET /api/state     latest snapshot        GET /api/trade     active trade + plan
  GET /api/journal   all journal rows       GET /api/analytics stats / equity / score distribution
  GET /api/alerts    recent alerts
"""
from __future__ import annotations

import json
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .analytics import compute_stats
from .engine import V4Engine

PAGE = r"""<!doctype html><html><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>NIFTY V4</title><style>
:root{--bg:#0f1218;--card:#181d27;--tx:#e7ecf3;--mu:#8b95a7;--g:#2ecc71;--r:#ff5c5c;--a:#f5b942;--b:#4da3ff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--tx);font:14px system-ui,sans-serif}
header{padding:12px 16px;display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid #232a38;flex-wrap:wrap;gap:6px}
h1{font-size:16px;margin:0}nav{display:flex;gap:4px;padding:8px 16px;overflow:auto}
nav button{background:var(--card);color:var(--mu);border:0;padding:8px 14px;border-radius:8px;cursor:pointer}
nav button.on{color:var(--tx);outline:1px solid var(--b)}main{padding:0 16px 24px;display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(300px,1fr))}
.card{background:var(--card);border-radius:12px;padding:14px}.card h2{font-size:12px;letter-spacing:.08em;color:var(--mu);margin:0 0 10px;text-transform:uppercase}
.state{font-size:20px;font-weight:700}.row{display:flex;align-items:center;gap:8px;margin:6px 0}.row span:first-child{width:92px;color:var(--mu)}
.bar{flex:1;height:8px;background:#232a38;border-radius:4px;overflow:hidden}.bar i{display:block;height:100%;background:var(--b)}
.buy{color:var(--g)}.sell{color:var(--r)}.pill{padding:2px 8px;border-radius:99px;background:#232a38}
table{width:100%;border-collapse:collapse}td,th{padding:6px 4px;text-align:left;border-bottom:1px solid #232a38;font-size:13px}
.reason div{margin:5px 0}.reason b{display:inline-block;width:100px;color:var(--mu);font-weight:500}.hide{display:none}svg{width:100%;height:140px}
</style></head><body>
<header><h1>NIFTY FRAMEWORK V4</h1><div><span id=price></span> <span class=pill id=ts></span></div></header>
<nav id=nav></nav><main id=main></main>
<script>
const tabs=['Home','Active Trade','Journal','Analytics'];let cur='Home',D={};
const $=s=>document.querySelector(s),f=(x,d=1)=>x==null?'-':Number(x).toFixed(d);
nav.innerHTML=tabs.map(t=>`<button data-t="${t}">${t}</button>`).join('');
nav.onclick=e=>{if(e.target.dataset.t){cur=e.target.dataset.t;draw()}};
const bar=(l,v)=>`<div class=row><span>${l}</span><div class=bar><i style="width:${v}%"></i></div><span>${f(v,0)}</span></div>`;
async function load(){try{const [s,j,a,al]=await Promise.all(['state','journal','analytics','alerts'].map(x=>fetch('/api/'+x).then(r=>r.json())));D={s,j,a,al};draw()}catch(e){}}
function draw(){document.querySelectorAll('nav button').forEach(b=>b.classList.toggle('on',b.dataset.t==cur));
const s=D.s;if(!s||!s.state){main.innerHTML='<div class=card>Waiting for data…</div>';return}
price.textContent=f(s.price,2);ts.textContent=s.ts;const c=s.direction=='BUY'?'buy':s.direction=='SELL'?'sell':'';
const sc=s.scores,T=s.active_trade||s.plan;
const home=`<div class=card><h2>State</h2><div class=state>${s.state}</div><div>Bias <b class="${c}">${s.direction}</b> · ${s.alignment}</div>
<div style="color:var(--mu);margin-top:6px">${s.risk_note||''}</div></div>
<div class=card><h2>Scores</h2>${['daily','hourly','m15','bias','setup','confirmation','quality'].map(k=>bar(k,sc[k])).join('')}</div>
<div class="card reason"><h2>Reason panel</h2>${Object.keys(s.reasons).length?Object.entries(s.reasons).map(([k,v])=>`<div><b>${k}</b>${v}</div>`).join(''):'No directional bias.'}</div>
<div class=card><h2>Trade panel</h2>${tradeHtml(s)}</div>`;
const html={'Home':home,'Active Trade':`<div class=card><h2>Active trade</h2>${tradeHtml(s)}</div>`,
'Journal':`<div class=card style="grid-column:1/-1;overflow:auto"><h2>Journal</h2><table><tr><th>Time</th><th>Dir</th><th>Entry</th><th>SL</th><th>TP</th><th>Result</th><th>R</th><th>Bias</th><th>Setup</th><th>Conf</th><th>Q</th></tr>${D.j.slice().reverse().map(t=>`<tr><td>${t.datetime.slice(5,16)}</td><td class=${t.direction=='BUY'?'buy':'sell'}>${t.direction}</td><td>${f(t.entry)}</td><td>${f(t.sl)}</td><td>${f(t.tp)}</td><td>${t.result}</td><td>${f(t.r_multiple,2)}</td><td>${f(t.bias,0)}</td><td>${f(t.setup,0)}</td><td>${f(t.confirmation,0)}</td><td>${f(t.trade_quality,0)}</td></tr>`).join('')}</table></div>`,
'Analytics':analytics()};main.innerHTML=html[cur]}
function tradeHtml(s){const t=s.active_trade||s.plan;if(!t)return'No trade.';const a=s.active_trade;
return `<div class=state><span class="${t.direction=='BUY'?'buy':'sell'}">${t.direction}</span> ${a?'(active)':'(plan)'}</div>
<div class=row><span>Entry</span>${f(t.entry,2)}</div><div class=row><span>Stop</span>${f(t.sl,2)}</div><div class=row><span>Target</span>${f(t.tp,2)}</div><div class=row><span>RR</span>${f(t.rr,2)}</div>
${a?`<div class=row><span>Qty</span>${a.qty}</div><div class=row><span>P&L</span>${f(a.unrealized_points)} pts</div>`:''}`}
function analytics(){const a=D.a,e=a.equity_curve,mn=Math.min(...e),mx=Math.max(...e),sp=(mx-mn)||1;
const pts=e.map((v,i)=>`${i/(Math.max(e.length-1,1))*300},${130-(v-mn)/sp*120}`).join(' ');
return `<div class=card><h2>Performance</h2><table>${[['Trades',a.trades],['Win rate',a.win_rate+'%'],['Expectancy',a.expectancy_r+' R'],['Profit factor',a.profit_factor],['Total',a.total_r+' R'],['Max drawdown',a.max_drawdown_r+' R']].map(r=>`<tr><td>${r[0]}</td><td>${r[1]}</td></tr>`).join('')}</table></div>
<div class=card><h2>Equity curve</h2><svg viewBox="0 0 300 140" preserveAspectRatio=none><polyline fill=none stroke="#4da3ff" stroke-width=2 points="${pts}"/></svg></div>
<div class=card><h2>Score distribution</h2><table><tr><th>Quality</th><th>Trades</th><th>Win %</th></tr>${a.score_distribution.map(r=>`<tr><td>${r.bin}</td><td>${r.trades}</td><td>${r.win_rate??'-'}</td></tr>`).join('')}</table></div>`}
load();setInterval(load,5000);
</script></body></html>"""


def make_handler(engine: V4Engine):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, body: bytes, ctype="application/json"):
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            p = self.path.split("?")[0]
            if p == "/":
                return self._send(PAGE.encode(), "text/html; charset=utf-8")
            snap = engine.snapshot
            if p == "/api/state":
                data = snap.to_dict() if snap else {}
            elif p == "/api/trade":
                d = snap.to_dict() if snap else {}
                data = {"active_trade": d.get("active_trade"), "plan": d.get("plan")}
            elif p == "/api/journal":
                data = engine.journal.all()
            elif p == "/api/analytics":
                st = compute_stats(engine.journal.all(closed_only=True), engine.cfg.risk.capital)
                st["equity_curve"] = st["equity_curve"]
                data = st
            elif p == "/api/alerts":
                data = [asdict(a) for a in engine.alerts.sent[-50:]]
            else:
                self.send_error(404)
                return
            self._send(json.dumps(data, default=str).encode())
    return H


def serve(engine: V4Engine, host="127.0.0.1", port=8765):
    srv = ThreadingHTTPServer((host, port), make_handler(engine))
    print(f"dashboard on http://{host}:{port}")
    srv.serve_forever()
