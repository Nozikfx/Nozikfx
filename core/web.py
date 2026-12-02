"""Kichik veb-server: /  (health), /app (Telegram Mini App — jonli grafik), /api/chart?id=..."""
import json
import logging
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import config as C
from core import live, store

log = logging.getLogger("forex-amd.web")

PAGE = r"""<!doctype html><html lang="uz"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">
<title>Jonli grafik</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<script src="https://cdn.jsdelivr.net/npm/lightweight-charts@4.1.3/dist/lightweight-charts.standalone.production.js"></script>
<script>if(!window.LightweightCharts){document.write('<script src="https://unpkg.com/lightweight-charts@4.1.3/dist/lightweight-charts.standalone.production.js"><\/script>')}</script>
<style>
:root{--bg:#0e1116;--fg:#e8ecf1;--mut:#8a94a3;--up:#26a69a;--dn:#ef5350;--card:#161b22}
@media (prefers-color-scheme: light){:root{--bg:#fff;--fg:#14181f;--mut:#667085;--card:#f3f5f8}}
*{box-sizing:border-box}html,body{height:100%;margin:0;background:var(--bg);color:var(--fg);font:14px -apple-system,Segoe UI,Roboto,sans-serif}
#top{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:10px 12px;padding-top:calc(10px + env(safe-area-inset-top,0px))}
#t1{font-weight:700;font-size:16px}#side{padding:2px 8px;border-radius:6px;font-weight:700;font-size:12px;margin-left:6px}
.buy{background:var(--up);color:#fff}.sell{background:var(--dn);color:#fff}
#st{color:var(--mut);font-size:12px;text-align:right}
#chart{position:absolute;left:0;right:0;top:56px;bottom:46px}
#bar{position:absolute;left:0;right:0;bottom:0;height:46px;padding:6px 12px calc(6px + env(safe-area-inset-bottom,0px));display:flex;gap:10px;align-items:center;justify-content:space-between;background:var(--card);font-size:12px;overflow-x:auto;white-space:nowrap}
#price{font-weight:700;font-size:15px}#err{color:var(--dn)}
</style></head><body>
<div id="top"><div><span id="t1">…</span><span id="side"></span></div><div id="st">yuklanmoqda…</div></div>
<div id="chart"></div>
<div id="bar"><span id="price">—</span><span id="lv"></span><span id="err"></span></div>
<script>
const tg=window.Telegram&&Telegram.WebApp; if(tg){tg.ready();tg.expand();}
const id=new URLSearchParams(location.search).get('id');
const dark=!window.matchMedia||!matchMedia('(prefers-color-scheme: light)').matches;
let chart,series,lines=[],first=true,lastKey='';
function init(){
  if(!window.LightweightCharts){document.getElementById('err').textContent='Grafik kutubxonasi yuklanmadi';return false}
  chart=LightweightCharts.createChart(document.getElementById('chart'),{
    layout:{background:{color:dark?'#0e1116':'#ffffff'},textColor:dark?'#c9d1d9':'#344054'},
    grid:{vertLines:{color:dark?'#1c2330':'#eef0f3'},horzLines:{color:dark?'#1c2330':'#eef0f3'}},
    timeScale:{timeVisible:true,secondsVisible:false,rightOffset:6},rightPriceScale:{borderVisible:false},
    crosshair:{mode:0},autoSize:true});
  series=chart.addCandlestickSeries({upColor:'#26a69a',downColor:'#ef5350',borderVisible:false,wickUpColor:'#26a69a',wickDownColor:'#ef5350'});
  return true}
function setLines(d){
  lines.forEach(l=>series.removePriceLine(l));lines=[];
  const add=(p,c,t,st)=>lines.push(series.createPriceLine({price:p,color:c,lineWidth:2,lineStyle:st||0,axisLabelVisible:true,title:t}));
  add(d.entry,'#4c8dff',d.entry_type==='LIMIT'?'LIMIT':'ENTRY',2);
  add(d.sl_cur||d.sl,'#ef5350',(d.sl_cur&&d.sl_cur!==d.sl)?'SL (BE)':'SL',0);
  d.tps.forEach((p,i)=>add(p,'#26a69a','TP'+(i+1),0));
}
async function load(){
  try{
    const r=await fetch('/api/chart?id='+encodeURIComponent(id),{cache:'no-store'});
    if(!r.ok){document.getElementById('err').textContent=r.status==404?'Signal topilmadi':'Xato '+r.status;return}
    const d=await r.json();document.getElementById('err').textContent='';
    document.getElementById('t1').textContent=d.pair.slice(0,3)+'/'+d.pair.slice(3)+' · '+d.tier;
    const s=document.getElementById('side');s.textContent=d.side;s.className=d.side==='BUY'?'buy':'sell';
    document.getElementById('st').innerHTML=d.status_text+'<br>'+new Date().toLocaleTimeString();
    const bars=d.candles.map(c=>({time:c[0],open:c[1],high:c[2],low:c[3],close:c[4]}));
    if(first){series.setData(bars);chart.timeScale().fitContent();first=false}
    else{bars.slice(-3).forEach(b=>series.update(b))}
    const key=[d.entry,d.sl_cur,d.tps.join()].join('|');if(key!==lastKey){setLines(d);lastKey=key}
    const last=bars[bars.length-1];const dec=d.decimals;
    const p=document.getElementById('price');p.textContent=last.close.toFixed(dec);p.style.color=last.close>=last.open?'#26a69a':'#ef5350';
    document.getElementById('lv').textContent='E '+d.entry.toFixed(dec)+' · SL '+(d.sl_cur||d.sl).toFixed(dec)+' · TP1 '+d.tps[0].toFixed(dec);
  }catch(e){document.getElementById('err').textContent='Aloqa xatosi'}
}
if(init()){load();setInterval(load,10000);}
</script></body></html>"""


def _status_text(s) -> str:
    st, res = s.get("status"), s.get("result")
    if st == "pending":
        return "⏳ Limit kutilmoqda"
    if st == "open":
        return f"🟢 Ochiq" + (f" · TP{s['max_tp']} olindi" if s.get("max_tp") else "")
    names = {"SL": "❌ SL", "EXP": "⏹ Muddati tugadi", "NOFILL": "⌛ To'lmadi", "MISSED": "⌛ O'tkazib yuborildi"}
    return names.get(res, f"✅ {res}")


def api_chart(signal_id: str):
    s = store.get_signal(signal_id)
    if not s:
        return 404, {"error": "not found"}
    df = live.recent(s["pair"], s["tier"])
    if df is None or df.empty:
        return 503, {"error": "no data"}
    from core import amd
    candles = [[int(ts.timestamp()), float(r.open), float(r.high), float(r.low), float(r.close)]
               for ts, r in df.iterrows()]
    return 200, dict(pair=s["pair"], tier=s["tier"], side=s["side"], entry=s["entry"], sl=s["sl"],
                     sl_cur=s.get("sl_cur", s["sl"]), tps=s["tps"], entry_type=s.get("etype", "LIMIT"),
                     status=s.get("status"), status_text=_status_text(s), decimals=amd.decimals(s["pair"]), candles=candles)


class _H(BaseHTTPRequestHandler):
    def _send(self, code, body: bytes, ctype="text/plain; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        try:
            if u.path == "/app":
                self._send(200, PAGE.encode(), "text/html; charset=utf-8")
            elif u.path == "/api/chart":
                sid = urllib.parse.parse_qs(u.query).get("id", [""])[0][:32]
                code, obj = api_chart(sid)
                self._send(code, json.dumps(obj).encode(), "application/json")
            else:
                self._send(200, b"OK")                      # health / self-ping
        except Exception as e:
            log.warning("web xato: %s", e)
            self._send(500, b"error")

    def log_message(self, *a):
        pass


def start(port: int = None):
    srv = ThreadingHTTPServer(("0.0.0.0", port or C.PORT), _H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    log.info("Web server :%s (health + /app)", srv.server_address[1])
    return srv
