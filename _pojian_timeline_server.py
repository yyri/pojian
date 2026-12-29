# -*- coding: utf-8 -*-
"""破茧公众号时间线本地服务。
- 读取破茧捕获的凭证(pojian_credential_probe.log)，逐号调 getmsg 聚合文章
- 后台定时刷新；提供美观 UI（全局时间倒序、账号筛选、搜索、点击阅读）
- 破茧点开文章时可打开 http://localhost:2024/?biz=<biz> 聚焦该号
用法: python _pojian_timeline_server.py [--port 2024] [--interval 1800] [--max-accounts 60]
"""
import http.server, socketserver, threading, json, os, time, datetime, argparse, urllib.parse, urllib.request, traceback, hashlib
import _pojian_timeline as tl

HERE = os.path.dirname(os.path.abspath(__file__))
PROBE = os.path.join(HERE, 'pojian_credential_probe.log')
NAMES_FILE = os.path.join(HERE, '_pojian_account_names.json')
DATA_FILE = os.path.join(HERE, '_pojian_timeline.json')
RUNTIME_FILE = os.path.join(HERE, 'pojian_runtime.json')


def read_runtime():
    opts = {'openArticle': False, 'openTimeline': True, 'skipOpened': True}
    if os.path.exists(RUNTIME_FILE):
        try:
            opts.update(json.load(open(RUNTIME_FILE, encoding='utf-8')))
        except Exception:
            pass
    return opts


def write_runtime(opts):
    cur = read_runtime()
    cur.update(opts)
    json.dump(cur, open(RUNTIME_FILE, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
    return cur


HIDDEN_FILE = os.path.join(HERE, 'pojian_hidden.json')


def read_hidden():
    if os.path.exists(HIDDEN_FILE):
        try:
            return set(json.load(open(HIDDEN_FILE, encoding='utf-8')))
        except Exception:
            return set()
    return set()


def write_hidden(keys):
    json.dump(sorted(keys), open(HIDDEN_FILE, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)


OPENED_FILE = os.path.join(HERE, 'pojian_opened_articles.json')
TIMELINE_OPENED_FILE = os.path.join(HERE, 'pojian_timeline_opened.json')
OPENED_WINDOW = 7 * 24 * 3600
OPENED_LOCK = threading.Lock()


def _recent_keys_from(path):
    keys = set()
    if not os.path.exists(path):
        return keys
    try:
        data = json.load(open(path, encoding='utf-8'))
    except Exception:
        return keys
    now = time.time()
    for k, v in data.items():
        ts = v.get('opened_at') if isinstance(v, dict) else v
        epoch = None
        if isinstance(ts, (int, float)):
            epoch = float(ts)
        elif isinstance(ts, str):
            try:
                epoch = datetime.datetime.fromisoformat(ts).timestamp()
            except Exception:
                epoch = None
        if epoch is not None and now - epoch < OPENED_WINDOW:
            keys.add(k)
    return keys


def opened_recent_keys():
    """近7天打开过的文章去重key集合（pojian共享记录 ∪ 时间线点击记录）。"""
    return _recent_keys_from(OPENED_FILE) | _recent_keys_from(TIMELINE_OPENED_FILE)


def _is_recent(v, now):
    ts = v.get('opened_at') if isinstance(v, dict) else v
    epoch = None
    if isinstance(ts, (int, float)):
        epoch = float(ts)
    elif isinstance(ts, str):
        try:
            epoch = datetime.datetime.fromisoformat(ts).timestamp()
        except Exception:
            epoch = None
    return epoch is not None and now - epoch < OPENED_WINDOW


def mark_opened(key, url):
    """时间线点击链接→记为已打开。写独立文件，避免与pojian进程内存快照写回互相覆盖。"""
    key = (key or '').strip()
    if not key:
        return
    with OPENED_LOCK:
        data = {}
        if os.path.exists(TIMELINE_OPENED_FILE):
            try:
                data = json.load(open(TIMELINE_OPENED_FILE, encoding='utf-8'))
            except Exception:
                data = {}
        now = time.time()
        pruned = {k: v for k, v in data.items() if _is_recent(v, now)}
        pruned[key] = {'url': url or '',
                       'opened_at': datetime.datetime.now().astimezone().isoformat(timespec='seconds')}
        tmp = TIMELINE_OPENED_FILE + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(pruned, f, ensure_ascii=False, indent=2)
        os.replace(tmp, TIMELINE_OPENED_FILE)


def article_dedup_key(x):
    """从文章URL算去重key，匹配pojian opened记录（与Go normalize_article_url一致）。"""
    try:
        u = urllib.parse.urlparse(x.get('url', ''))
        q = urllib.parse.parse_qs(u.query)
        biz = q.get('__biz', [''])[0]
        mid = q.get('mid', [''])[0]
        idx = q.get('idx', [''])[0]
        sn = q.get('sn', [''])[0]
        if biz and mid and sn:
            return 'biz=%s&mid=%s&idx=%s&sn=%s' % (biz, mid, idx, sn)
        if u.path:
            return u.path + '?' + u.query
    except Exception:
        pass
    return None


CRED_FILE = os.path.join(HERE, 'pojian_cred_status.json')
CRED_STATUS = {}


def load_cred():
    global CRED_STATUS
    if os.path.exists(CRED_FILE):
        try:
            CRED_STATUS = json.load(open(CRED_FILE, encoding='utf-8'))
        except Exception:
            CRED_STATUS = {}
    # 旧状态缺 key_sig：当探针未比上次聚合结果新时，用当前 key 补齐指纹（下次聚合可跳过未变化的失效号）
    try:
        if os.path.exists(PROBE) and os.path.exists(DATA_FILE) and os.path.getmtime(PROBE) <= os.path.getmtime(DATA_FILE):
            for a in tl.extract_accounts(PROBE):
                v = CRED_STATUS.get(a['biz'])
                if isinstance(v, dict) and 'key_sig' not in v:
                    v['key_sig'] = key_sig(a.get('key', ''))
    except Exception:
        pass


def save_cred():
    json.dump(CRED_STATUS, open(CRED_FILE, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)

STATE = {'articles': [], 'accounts': [], 'last_refresh': 0, 'refreshing': False, 'error': ''}
LOCK = threading.Lock()
CFG = {'port': 2024, 'interval': 300, 'max_accounts': 200, 'per_account': 12}
RATE_INTERVAL = 1.5    # 刷新队列两次 getmsg 的间隔（秒）：单 worker 限速，避免一窝蜂被限流
REFRESH_QUEUE = []     # 待刷新任务 {'biz','acct','sig','prio'}，prio 0=新key优先
QUEUE_SEEN = set()     # 已入队/处理中的 (biz, sig)，防重复
QUEUE_CV = threading.Condition()   # 保护 REFRESH_QUEUE / QUEUE_SEEN
LATEST_ACCTS = {}      # biz -> (sig, acct)：探针最新凭证，用于丢弃已过期的队列任务


def load_names():
    if os.path.exists(NAMES_FILE):
        try:
            return json.load(open(NAMES_FILE, encoding='utf-8'))
        except Exception:
            return {}
    return {}


def resolve_names(accts):
    """对未知昵称的号调 profile_ext?action=home&f=json 取 bizinfo.nickname，缓存。"""
    names = load_names()
    changed = False
    for a in accts:
        biz = a['biz']
        if names.get(biz):
            continue
        try:
            p = {'action': 'home', '__biz': biz, 'scene': '124', 'uin': a.get('uin', ''),
                 'key': a['key'], 'pass_ticket': a.get('pass_ticket', ''),
                 'devicetype': 'UnifiedPCWindows', 'version': 'f2541022', 'lang': 'zh_CN', 'f': 'json'}
            req = urllib.request.Request('https://mp.weixin.qq.com/mp/profile_ext?' + urllib.parse.urlencode(p),
                                         headers={'User-Agent': tl.UA})
            d = json.load(urllib.request.urlopen(req, timeout=20))
            nick = (d.get('bizinfo') or {}).get('nickname', '')
            if nick:
                names[biz] = nick
                changed = True
            time.sleep(0.8)
        except Exception:
            pass
    if changed:
        json.dump(names, open(NAMES_FILE, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
    return names


def key_sig(key):
    """凭证 key 指纹（不落盘明文，用于判断该号 key 是否变化）。"""
    return hashlib.sha1((key or '').encode('utf-8')).hexdigest()[:12]


def enqueue_refresh(force_all=False):
    """扫描探针凭证生成限速刷新队列：新 key/新号优先(prio 0)，现有有效号随后(prio 1)；
    key 未变化且上次已判失效(-3)的号跳过，避免无意义请求。返回 (新key数, 其它数)。"""
    accts = tl.extract_accounts(PROBE) if os.path.exists(PROBE) else []
    accts = accts[:CFG['max_accounts']]
    added_new = added_old = 0
    with QUEUE_CV:
        for a in accts:
            biz = a['biz']
            sig = key_sig(a.get('key', ''))
            LATEST_ACCTS[biz] = (sig, a)
            prev = CRED_STATUS.get(biz, {})
            is_new_key = (not prev) or (prev.get('key_sig') != sig)
            if prev and not is_new_key and not prev.get('valid') and str(prev.get('error', '')).startswith('ret=-3'):
                continue  # key 未变且已失效：跳过
            if (not force_all and prev and not is_new_key and prev.get('valid')
                    and time.time() - prev.get('last_ok', 0) < 120):
                continue  # 最近刚刷新成功，避免同一波多条捕获行重复入队刷新
            if (biz, sig) in QUEUE_SEEN:
                continue
            prio = 0 if (is_new_key or force_all) else 1
            REFRESH_QUEUE.append({'biz': biz, 'acct': a, 'sig': sig, 'prio': prio})
            QUEUE_SEEN.add((biz, sig))
            if prio == 0:
                added_new += 1
            else:
                added_old += 1
        REFRESH_QUEUE.sort(key=lambda t: t['prio'])
        if REFRESH_QUEUE:
            QUEUE_CV.notify_all()
    return added_new, added_old


def apply_articles(biz, name, arts):
    """把某号最新文章合并进 STATE/DATA_FILE（保留其它号）。"""
    with LOCK:
        others = [x for x in STATE['articles'] if x.get('biz') != biz]
        merged = others + arts
        merged.sort(key=lambda x: x.get('time', 0), reverse=True)
        STATE['articles'] = merged
        acc = next((v for v in STATE['accounts'] if v['biz'] == biz), None)
        if acc is None:
            STATE['accounts'].append({'biz': biz, 'name': name, 'count': len(arts), 'fresh': True})
            STATE['accounts'].sort(key=lambda v: v['name'])
        else:
            acc['name'] = name
            acc['count'] = len(arts)
            acc['fresh'] = True
        STATE['last_refresh'] = time.time()
        STATE['error'] = ''
        snapshot = STATE['articles']
    tmp = DATA_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(snapshot, f, ensure_ascii=False)
    os.replace(tmp, DATA_FILE)


def process_refresh_task(task):
    a = task['acct']
    biz = task['biz']
    sig = task['sig']
    cur = LATEST_ACCTS.get(biz)
    if cur and cur[0] != sig:
        return 0  # 该号已有更新的 key 入队，丢弃旧任务
    prev = CRED_STATUS.get(biz, {})
    names = load_names()
    name = names.get(biz, '')
    if not name:
        try:
            name = resolve_names([a]).get(biz, '')
        except Exception:
            name = ''
    if not name:
        name = prev.get('name') or biz
    try:
        arts, err = tl.getmsg(a, CFG['per_account'])
    except Exception as e:
        arts, err = None, str(e)[:80]
    now = time.time()
    ok = err is None
    CRED_STATUS[biz] = {'name': name, 'last_check': now,
                        'last_ok': now if ok else prev.get('last_ok', 0),
                        'valid': ok, 'error': '' if ok else (err or '无数据'),
                        'key_sig': sig}
    save_cred()
    if ok and arts:
        for x in arts:
            x['account'] = name
            x['biz'] = biz
        apply_articles(biz, name, arts)
        return len(arts)
    return 0


def refresh_worker():
    """单 worker 顺序处理刷新队列，每次 getmsg 间隔 RATE_INTERVAL 秒；新 key 任务优先。"""
    while True:
        with QUEUE_CV:
            while not REFRESH_QUEUE:
                with LOCK:
                    STATE['refreshing'] = False
                QUEUE_CV.wait(timeout=5)
            task = REFRESH_QUEUE.pop(0)
            with LOCK:
                STATE['refreshing'] = True
        try:
            n = process_refresh_task(task)
            print('[refresh] %s -> %s' % (task['biz'][:16], ('%d 篇' % n) if n else '失败/无更新'), flush=True)
        except Exception as e:
            with LOCK:
                STATE['error'] = str(e)[:120]
            print('[refresh] 异常:', e, flush=True)
        finally:
            with QUEUE_CV:
                QUEUE_SEEN.discard((task['biz'], task['sig']))
        time.sleep(RATE_INTERVAL)


def refresh_loop():
    """监听探针日志变化 → 入队刷新（由 refresh_worker 限速处理，新 key 优先，不做全量并发）。"""
    try:
        pm = os.path.getmtime(PROBE) if os.path.exists(PROBE) else 0
        dm = os.path.getmtime(DATA_FILE) if os.path.exists(DATA_FILE) else 0
        # 启动不立即全量拉取：仅当凭证日志比上次聚合结果新（停机期间有点击）才补入队
        last_mtime = pm if pm <= dm else -1.0
    except Exception:
        last_mtime = -1.0
    if last_mtime == -1.0:
        enqueue_refresh()
        last_mtime = os.path.getmtime(PROBE) if os.path.exists(PROBE) else 0
    while True:
        try:
            mtime = os.path.getmtime(PROBE) if os.path.exists(PROBE) else 0
            if mtime != last_mtime:
                last_mtime = mtime
                n_new, n_old = enqueue_refresh()
                print('[refresh] 探针变化：入队 新key %d 个 / 其它 %d 个' % (n_new, n_old), flush=True)
        except Exception as e:
            with LOCK:
                STATE['error'] = str(e)[:120]
        time.sleep(3)


UI = r"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>破茧公众号时间线</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<link rel="alternate icon" href="/favicon.ico">
<style>
:root{--g:#07c160;--bg:#f6f7f9;--card:#fff;--tx:#1a1a1a;--sub:#888}
*{box-sizing:border-box}body{margin:0;font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;background:var(--bg);color:var(--tx)}
header{position:sticky;top:0;background:var(--card);border-bottom:1px solid #eee;padding:14px 20px;z-index:10;box-shadow:0 1px 4px rgba(0,0,0,.04)}
h1{font-size:18px;margin:0;display:flex;align-items:center;gap:8px}
.toprow{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:10px;flex-wrap:wrap}
h1 .dot{width:10px;height:10px;border-radius:50%;background:var(--g)}
.ctrl{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
select,input{padding:7px 12px;border:1px solid #ddd;border-radius:8px;font-size:14px;background:#fff}
input{flex:1;min-width:160px}
button{padding:7px 16px;border:none;border-radius:8px;background:var(--g);color:#fff;font-size:14px;cursor:pointer}
button:disabled{opacity:.5}
.meta{font-size:12px;color:var(--sub);margin-left:auto}
main{max-width:1200px;margin:0 auto;padding:18px 16px 60px}
.day{font-size:14px;color:var(--tx);font-weight:600;margin:24px 0 10px;padding-left:4px;border-left:3px solid var(--g);padding-left:10px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:14px;align-items:start}
.daygrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:14px;align-items:start}
.dayblock .day{margin-top:0}
.card{background:var(--card);border-radius:12px;padding:14px 16px;box-shadow:0 1px 3px rgba(0,0,0,.05)}
.aname{font-size:14px;font-weight:600;color:var(--g);margin-bottom:6px;display:flex;justify-content:space-between;align-items:baseline;gap:8px}
.aname .cnt{color:#bbb;font-weight:400;font-size:12px}
.nameright{display:inline-flex;align-items:center;gap:8px;flex:none}
.skipdaybtn{font-size:11px;font-weight:400;color:#888;background:#f0f0f0;border:none;border-radius:4px;padding:2px 8px;cursor:pointer;white-space:nowrap}
.skipdaybtn:hover{background:#e0e0e0;color:#333}
.push{padding:9px 0;border-top:1px solid #f0f0f0}
.push:first-of-type{border-top:none}
.pt{font-size:11px;color:#bbb;margin-right:6px}
.main a{font-size:14.5px;color:var(--tx);text-decoration:none;line-height:1.45;font-weight:500}
.imgtag{display:inline-block;font-size:10.5px;color:#fff;background:#fa9d3b;border-radius:4px;padding:0 5px;margin-right:5px;vertical-align:middle}
.origtag{display:inline-block;font-size:10.5px;color:#fff;background:#07c160;border-radius:4px;padding:0 5px;margin-right:5px;vertical-align:middle}
.reposttag{display:inline-block;font-size:10.5px;color:#fff;background:#9aa0a6;border-radius:4px;padding:0 5px;margin-right:5px;vertical-align:middle}
.skiptag{display:inline-block;font-size:10.5px;color:#fff;background:#c0392b;border-radius:4px;padding:0 5px;margin-right:5px;vertical-align:middle}
.main{display:flex;align-items:baseline;gap:6px}
.mtitle{flex:1}
.skipbtn{flex:none;font-size:11px;color:#999;background:#f0f0f0;border:none;border-radius:4px;padding:2px 9px;cursor:pointer}
.skipbtn:hover{background:#e0e0e0;color:#333}
.phidden{opacity:.45}
.swrow{display:flex;gap:28px;margin-top:10px;flex-wrap:wrap}
.sw2{display:inline-flex;align-items:center;gap:6px;font-size:13px;color:#444;cursor:pointer;user-select:none;flex:0 0 auto}
.sw2 input{width:15px;height:15px;min-width:0;accent-color:#07c160;cursor:pointer;flex:0 0 auto;margin:0;padding:0}
.sw2 span{flex:0 0 auto}
.main a:hover{color:var(--g)}
.dg{font-size:12px;color:var(--sub);margin-top:3px;line-height:1.4}
.subs{margin-top:6px;padding-left:10px;border-left:2px solid #e8f7ee}
.sub{margin-top:5px}
.sub a{font-size:12.5px;color:#666;text-decoration:none;line-height:1.4}
.sub a:hover{color:var(--g)}
.sub .pt{font-size:10.5px}
.empty{text-align:center;color:var(--sub);padding:60px 0}
</style></head><body>
<header>
<div class="toprow"><h1><span class="dot"></span>破茧公众号时间线</h1><span class="meta" id="meta"></span></div>
<div class="ctrl">
<select id="acc"><option value="">全部公众号</option></select>
<select id="kind"><option value="">全部类型</option><option value="article">普通文章</option><option value="image">贴图</option></select>
<label style="font-size:13px;color:#666;display:flex;align-items:center;gap:4px;white-space:nowrap"><input type="checkbox" id="showHidden" style="flex:none;min-width:0">显示已跳过</label>
<input id="q" placeholder="搜索标题 / 摘要…">
<button id="rf" onclick="doRefresh()">刷新</button>
<a href="/settings" style="font-size:14px;color:#07c160;text-decoration:none;padding:7px 10px">设置</a>
<a href="/credentials" style="font-size:14px;color:#07c160;text-decoration:none;padding:7px 10px">凭证状态</a>
</div>
<div class="swrow">
<label class="sw2"><input type="checkbox" id="swArticle"><span>点开时打开原文</span></label>
<label class="sw2"><input type="checkbox" id="swTimeline"><span>点开时打开时间线</span></label>
<label class="sw2"><input type="checkbox" id="swSkipOpened"><span>跳过近7天已读</span></label>
</div>
</header>
<div id="credbar" style="display:none;background:#fdecea;color:#c0392b;padding:10px 20px;font-size:13px;border-bottom:1px solid #f5c6cb"></div>
<main id="list"><div class="empty">加载中…</div></main>
<script>
let DATA=[],ACCTS=[];
const biz=new URLSearchParams(location.search).get('biz')||'';
function fmt(t){const d=new Date(t*1000);const p=n=>String(n).padStart(2,'0');return p(d.getHours())+':'+p(d.getMinutes());}
function day(t){const d=new Date(t*1000);return d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0');}
function esc(s){return (s||'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));}
function isImg(x){return x.show_type==5||(x.url||'').indexOf('image_detail')>=0;}
function tags(x){var t='';if(isImg(x))t+='<span class="imgtag">贴图</span>';if(x.copyright==11)t+='<span class="origtag">原创</span>';else if(x.copyright==100)t+='<span class="reposttag">转载</span>';return t;}
function link(x){return tags(x)+(x.url?'<a href="'+esc(x.url)+'" target="_blank" data-dk="'+esc(x.dedup_key||'')+'" onclick="markRead(this)">'+esc(x.title)+'</a>':esc(x.title));}
function markRead(a){var k=a.getAttribute('data-dk');if(!k)return;for(const x of DATA){if(x.dedup_key===k)x.opened_recent=true;}try{fetch('/mark-opened',{method:'POST',headers:{'Content-Type':'application/json'},keepalive:true,body:JSON.stringify({key:k,url:a.href})}).catch(function(){});}catch(e){}setTimeout(render,60);}
let HIDDEN=new Set();
function dayPushKeys(biz,d){var s=new Set();for(const x of DATA){if(x.biz===biz&&day(x.time)===d)s.add(biz+'|'+(x.push_id||('t'+x.title)));}return Array.from(s);}
function buildCard(A,showHidden,skipOpened,d){
 const pushes=Object.values(A.pushes).sort((a,b)=>b.time-a.time);
 const dkeys=dayPushKeys(A.biz,d);
 const allHid=dkeys.length>0&&dkeys.every(k=>HIDDEN.has(k));
 let inner='';let shown=0;
 for(const P of pushes){
   const key=A.biz+'|'+P.pid;const hid=HIDDEN.has(key);
   if(hid&&!showHidden)continue;
   if(skipOpened&&P.main&&P.main.opened_recent)continue; // 主文章近7天已读→整条推送(含子文章)隐藏
   shown++;
   inner+='<div class="push'+(hid?' phidden':'')+'">';
   if(P.main){inner+='<div class="main"><span class="pt">'+fmt(P.main.time)+'</span><span class="mtitle">'+(hid?'<span class="skiptag">已跳过</span>':'')+link(P.main)+'</span><button class="skipbtn" data-key="'+esc(key)+'" onclick="toggleSkip(this)">'+(hid?'恢复':'跳过')+'</button></div>'
     +(P.main.digest?'<div class="dg">'+esc(P.main.digest.slice(0,60))+'</div>':'');}
   if(P.subs.length){let sh='';
     for(const s of P.subs){if(skipOpened&&s.opened_recent)continue;sh+='<div class="sub"><span class="pt">'+fmt(s.time)+'</span>'+link(s)+'</div>';}
     if(sh)inner+='<div class="subs">'+sh+'</div>';}
   inner+='</div>';
 }
 if(!shown)return '';
 return '<div class="card"><div class="aname"><span>'+esc(A.name)+'</span><span class="nameright"><span class="cnt">'+shown+' 条</span><button class="skipdaybtn" data-biz="'+esc(A.biz)+'" data-day="'+esc(d)+'" onclick="toggleSkipDay(this)">'+(allHid?'恢复当天':'跳过当天')+'</button></span></div>'+inner+'</div>';
}
function render(){
 const q=document.getElementById('q').value.trim().toLowerCase();
 const acc=document.getElementById('acc').value;
 const kind=document.getElementById('kind').value;
 const showHidden=document.getElementById('showHidden').checked;
 const skipOpened=document.getElementById('swSkipOpened').checked;
 let items=DATA.filter(x=>(!acc||x.biz===acc)&&(!q||(x.title+x.digest+x.account).toLowerCase().includes(q))&&(!kind||(kind==='image'?isImg(x):!isImg(x))));
 const list=document.getElementById('list');
 const empty='<div class="empty">没有匹配的文章（可能都被跳过了，勾选“显示已跳过”查看）</div>';
 if(!items.length){list.innerHTML=empty;return;}
 const days={};
 for(const x of items){
   const d=day(x.time);
   const D=days[d]||(days[d]={});
   const A=D[x.biz]||(D[x.biz]={name:x.account,biz:x.biz,latest:0,pushes:{}});
   A.latest=Math.max(A.latest,x.time);
   const pid=x.push_id||('t'+x.title);
   const P=A.pushes[pid]||(A.pushes[pid]={main:null,subs:[],time:x.time,pid:pid});
   P.time=Math.max(P.time,x.time);
   if(x.role==='sub')P.subs.push(x);else P.main=x;
 }
 const dayKeys=Object.keys(days).sort().reverse();
 let html='';
 if(acc){
   // 单一公众号：每天一块，3列并排，避免每天一篇时浪费宽度
   let blocks='';
   for(const d of dayKeys){
     let cards='';for(const A of Object.values(days[d]))cards+=buildCard(A,showHidden,skipOpened,d);
     if(cards)blocks+='<div class="dayblock"><div class="day">'+d+'</div>'+cards+'</div>';
   }
   html=blocks?'<div class="daygrid">'+blocks+'</div>':empty;
 }else{
   for(const d of dayKeys){
     let grid='';const accs=Object.values(days[d]).sort((a,b)=>b.latest-a.latest);
     for(const A of accs)grid+=buildCard(A,showHidden,skipOpened,d);
     if(grid)html+='<div class="day">'+d+'</div><div class="grid">'+grid+'</div>';
   }
   if(!html)html=empty;
 }
 list.innerHTML=html;
}
async function loadHidden(){try{var r=await fetch('/hidden');var j=await r.json();HIDDEN=new Set(j.hidden||[]);}catch(e){}}
async function toggleSkip(btn){
 var key=btn.dataset.key;var act=HIDDEN.has(key)?'remove':'add';
 try{await fetch('/hidden',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:act,key:key})});}catch(e){}
 if(act==='add')HIDDEN.add(key);else HIDDEN.delete(key);
 render();
}
async function toggleSkipDay(btn){
 var biz=btn.dataset.biz;var d=btn.dataset.day;
 var keys=dayPushKeys(biz,d);
 if(!keys.length)return;
 var allH=keys.every(function(k){return HIDDEN.has(k);});
 var act=allH?'remove':'add';
 try{await fetch('/hidden',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:act,keys:keys})});}catch(e){}
 for(const k of keys){if(act==='add')HIDDEN.add(k);else HIDDEN.delete(k);}
 render();
}
async function loadOptions(){try{var r=await fetch('/options');var j=await r.json();
 document.getElementById('swArticle').checked=!!j.openArticle;
 document.getElementById('swTimeline').checked=!!j.openTimeline;
 document.getElementById('swSkipOpened').checked=j.skipOpened!==false;}catch(e){}}
async function saveOptions(){var body={openArticle:document.getElementById('swArticle').checked,openTimeline:document.getElementById('swTimeline').checked,skipOpened:document.getElementById('swSkipOpened').checked};
 try{await fetch('/options',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});}catch(e){}}
async function loadCredBanner(){try{var r=await fetch('/credstatus');var j=await r.json();
 var bad=(j.status||[]).filter(function(x){return !x.valid;}).length;
 var bar=document.getElementById('credbar');
 if(bad>0){bar.style.display='block';bar.innerHTML='⚠ 有 '+bad+' 个公众号凭证已失效，聚合无法拉取新文章。请打开 pojian 点开这些号的文章刷新凭证。 <a href="/credentials" style="color:#c0392b;font-weight:600">查看凭证状态 →</a>';}
 else{bar.style.display='none';}}catch(e){}}
async function load(){
 const r=await fetch('/data.json');const j=await r.json();
 DATA=j.articles;ACCTS=j.accounts;
 const sel=document.getElementById('acc');const cur=sel.value;
 sel.innerHTML='<option value="">全部公众号 ('+ACCTS.length+')</option>'+ACCTS.map(a=>'<option value="'+a.biz+'">'+esc(a.name)+' ('+a.count+')</option>').join('');
 sel.value=biz||cur;
 const m=document.getElementById('meta');
 m.textContent='共 '+DATA.length+' 篇 · 数据更新于 '+new Date(j.last_refresh*1000).toLocaleString('zh-CN',{hour12:false})+(j.refreshing?' · 刷新中…':'');
 await loadHidden();
 await loadCredBanner();
 render();
}
async function doRefresh(){
 const b=document.getElementById('rf');b.disabled=true;b.textContent='刷新中…';
 await fetch('/refresh',{method:'POST'});
 setTimeout(async()=>{await load();b.disabled=false;b.textContent='刷新';},1500);
}
document.getElementById('q').addEventListener('input',render);
document.getElementById('acc').addEventListener('change',render);
document.getElementById('kind').addEventListener('change',render);
document.getElementById('showHidden').addEventListener('change',render);
document.getElementById('swArticle').addEventListener('change',saveOptions);
document.getElementById('swTimeline').addEventListener('change',saveOptions);
document.getElementById('swSkipOpened').addEventListener('change',function(){saveOptions();render();});
load();loadOptions();setInterval(load,10000);
</script></body></html>"""


SETTINGS_HTML = r"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>破茧设置</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<link rel="alternate icon" href="/favicon.ico">
<style>body{font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;background:#f6f7f9;margin:0;color:#1a1a1a}
header{background:#fff;padding:16px 20px;border-bottom:1px solid #eee;font-size:18px;font-weight:600}
main{max-width:640px;margin:0 auto;padding:24px 16px}
.card{background:#fff;border-radius:12px;padding:18px 20px;margin-bottom:14px;box-shadow:0 1px 3px rgba(0,0,0,.05)}
.row{display:flex;align-items:center;justify-content:space-between;gap:16px}
.row .txt h3{margin:0 0 4px;font-size:15px}
.row .txt p{margin:0;font-size:13px;color:#888;line-height:1.4}
.sw{position:relative;width:48px;height:28px;flex:none}
.sw input{opacity:0;width:0;height:0}
.sl{position:absolute;inset:0;background:#ccc;border-radius:28px;transition:.2s;cursor:pointer}
.sl:before{content:"";position:absolute;width:22px;height:22px;left:3px;top:3px;background:#fff;border-radius:50%;transition:.2s}
.sw input:checked+.sl{background:#07c160}
.sw input:checked+.sl:before{transform:translateX(20px)}
.note{font-size:13px;color:#888;line-height:1.6;margin-top:8px}
a{color:#07c160;text-decoration:none}
#msg{font-size:13px;color:#07c160;margin-top:12px;min-height:18px}
</style></head><body>
<header>破茧设置 · 点开文章时的动作</header>
<main>
<div class="card"><div class="row"><div class="txt"><h3>在系统浏览器打开原文</h3><p>点开公众号文章时，用系统默认浏览器打开文章本身去阅读</p></div>
<label class="sw"><input type="checkbox" id="openArticle"><span class="sl"></span></label></div></div>
<div class="card"><div class="row"><div class="txt"><h3>在系统浏览器打开时间线</h3><p>点开文章时，用系统默认浏览器打开公众号聚合时间线</p></div>
<label class="sw"><input type="checkbox" id="openTimeline"><span class="sl"></span></label></div></div>
<div class="note">两个开关独立：可都开、开一个、或都关。<b>都关</b>＝保持微信原样（文章在微信内打开，不干预）。<br>开关即时生效，无需重启破茧。时间线页面：<a href="/" target="_blank">localhost:2024</a></div>
<div id="msg"></div>
</main>
<script>
function show(m){var e=document.getElementById('msg');e.textContent=m;setTimeout(function(){e.textContent='';},2000);}
async function load(){var r=await fetch('/options');var j=await r.json();
 document.getElementById('openArticle').checked=!!j.openArticle;
 document.getElementById('openTimeline').checked=!!j.openTimeline;}
async function save(){var body={openArticle:document.getElementById('openArticle').checked,openTimeline:document.getElementById('openTimeline').checked};
 var r=await fetch('/options',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
 if(r.ok)show('已保存，即时生效');else show('保存失败');}
document.getElementById('openArticle').addEventListener('change',save);
document.getElementById('openTimeline').addEventListener('change',save);
load();
</script></body></html>"""


CRED_HTML = r"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>破茧凭证状态</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<link rel="alternate icon" href="/favicon.ico">
<style>body{font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;background:#f6f7f9;margin:0;color:#1a1a1a}
header{background:#fff;padding:16px 20px;border-bottom:1px solid #eee;font-size:18px;font-weight:600;display:flex;justify-content:space-between;align-items:center}
header a{font-size:14px;color:#07c160;text-decoration:none;font-weight:400}
main{max-width:900px;margin:0 auto;padding:20px 16px}
.note{font-size:13px;color:#888;line-height:1.6;margin-bottom:14px}
table{width:100%;border-collapse:collapse;background:#fff;border-radius:10px;overflow:hidden;box-shadow:0 1px 3px rgba(0,0,0,.05)}
th,td{padding:10px 14px;text-align:left;font-size:13px;border-bottom:1px solid #f0f0f0}
th{background:#fafafa;color:#666;font-weight:600}
.ok{color:#07c160;font-weight:600}.bad{color:#c0392b;font-weight:600}
.err{color:#c0392b;font-size:12px}
.sum{font-size:14px;margin-bottom:12px}
</style></head><body>
<header><span>破茧 · 公众号凭证状态</span><a href="/">← 返回时间线</a></header>
<main>
<div class="note">凭证由 pojian 在你点开文章时捕获，<b>每个公众号的凭证相互独立</b>（打开哪个号的文章只刷新哪个号）；凭证约几小时过期，失效后需在 pojian 里点开<b>该号</b>文章刷新。下表随聚合自动更新。</div>
<div class="sum" id="sum"></div>
<table><thead><tr><th>公众号</th><th>状态</th><th>最后成功更新</th><th>最后检查</th><th>错误</th></tr></thead><tbody id="tb"></tbody></table>
</main>
<script>
function fmt(t){if(!t)return '—';var d=new Date(t*1000);return d.toLocaleString('zh-CN',{hour12:false});}
function esc(s){return (s||'').replace(/[&<>]/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;'}[c];});}
async function load(){
 var r=await fetch('/credstatus');var j=await r.json();
 var rows=j.status||[];var bad=rows.filter(function(x){return !x.valid;}).length;
 document.getElementById('sum').innerHTML='共 '+rows.length+' 个号 · <span class="ok">有效 '+(rows.length-bad)+'</span> · <span class="bad">失效 '+bad+'</span>'+(bad?' · 请打开 pojian 点开失效号的文章刷新凭证':'');
 var html='';
 rows.sort(function(a,b){return (a.valid?1:0)-(b.valid?1:0)||(b.last_ok||0)-(a.last_ok||0);});
 for(var x of rows){
   html+='<tr><td>'+esc(x.name)+'</td><td>'+(x.valid?'<span class="ok">有效</span>':'<span class="bad">失效</span>')+'</td><td>'+fmt(x.last_ok)+'</td><td>'+fmt(x.last_check)+'</td><td class="err">'+esc(x.error||'')+'</td></tr>';
 }
 document.getElementById('tb').innerHTML=html||'<tr><td colspan="5">暂无凭证（打开 pojian 点开文章后捕获）</td></tr>';
}
load();setInterval(load,15000);
</script></body></html>"""


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype='application/json; charset=utf-8'):
        data = body.encode('utf-8') if isinstance(body, str) else body
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.send_header('Content-Length', '0')
        self.end_headers()

    def do_GET(self):
        p = urllib.parse.urlparse(self.path).path
        if p == '/' or p == '/index.html':
            self._send(200, UI, 'text/html; charset=utf-8')
        elif p in ('/favicon.ico', '/favicon.svg'):
            ico = p.endswith('.ico')
            fp = os.path.join(HERE, '_pojian_favicon.ico' if ico else '_pojian_favicon.svg')
            if os.path.exists(fp):
                with open(fp, 'rb') as f:
                    self._send(200, f.read(), 'image/x-icon' if ico else 'image/svg+xml')
            else:
                self._send(404, b'', 'text/plain')
        elif p == '/data.json':
            opened = opened_recent_keys()
            with LOCK:
                arts = []
                for x in STATE['articles']:
                    y = dict(x)
                    k = article_dedup_key(x)
                    y['opened_recent'] = bool(k and k in opened)
                    y['dedup_key'] = k or ''
                    arts.append(y)
                payload = {'articles': arts, 'accounts': STATE['accounts'],
                           'last_refresh': STATE['last_refresh'], 'refreshing': STATE['refreshing'],
                           'error': STATE['error']}
            self._send(200, json.dumps(payload, ensure_ascii=False))
        elif p == '/health':
            self._send(200, json.dumps({'ok': True, 'articles': len(STATE['articles'])}))
        elif p == '/settings':
            self._send(200, SETTINGS_HTML, 'text/html; charset=utf-8')
        elif p == '/options':
            self._send(200, json.dumps(read_runtime(), ensure_ascii=False))
        elif p == '/hidden':
            self._send(200, json.dumps({'hidden': sorted(read_hidden())}, ensure_ascii=False))
        elif p == '/credentials':
            self._send(200, CRED_HTML, 'text/html; charset=utf-8')
        elif p == '/credstatus':
            rows = [dict(v, biz=k) for k, v in CRED_STATUS.items()]
            self._send(200, json.dumps({'status': rows}, ensure_ascii=False))
        else:
            self._send(404, json.dumps({'error': 'not found'}))

    def do_POST(self):
        p = urllib.parse.urlparse(self.path).path
        if p == '/refresh':
            n_new, n_old = enqueue_refresh(force_all=True)
            self._send(200, json.dumps({'ok': True, 'queued_new': n_new, 'queued': n_old}))
        elif p == '/options':
            try:
                n = int(self.headers.get('Content-Length', 0))
                body = json.loads(self.rfile.read(n).decode('utf-8')) if n else {}
                cur = write_runtime({k: bool(body[k]) for k in ('openArticle', 'openTimeline', 'skipOpened') if k in body})
                self._send(200, json.dumps(cur, ensure_ascii=False))
            except Exception as e:
                self._send(400, json.dumps({'error': str(e)}))
        elif p == '/hidden':
            try:
                n = int(self.headers.get('Content-Length', 0))
                body = json.loads(self.rfile.read(n).decode('utf-8')) if n else {}
                hidden = read_hidden()
                toks = body.get('keys')
                if not isinstance(toks, list):
                    toks = [body.get('key', '')]
                toks = [k for k in toks if k]
                if toks:
                    if body.get('action') == 'remove':
                        for k in toks:
                            hidden.discard(k)
                    else:
                        for k in toks:
                            hidden.add(k)
                    write_hidden(hidden)
                self._send(200, json.dumps({'hidden': sorted(hidden)}, ensure_ascii=False))
            except Exception as e:
                self._send(400, json.dumps({'error': str(e)}))
        elif p == '/mark-opened':
            try:
                n = int(self.headers.get('Content-Length', 0))
                body = json.loads(self.rfile.read(n).decode('utf-8')) if n else {}
                mark_opened(body.get('key', ''), body.get('url', ''))
                self._send(200, json.dumps({'ok': True}))
            except Exception as e:
                self._send(400, json.dumps({'error': str(e)}))
        else:
            self._send(404, json.dumps({'error': 'not found'}))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=2024)
    ap.add_argument('--interval', type=int, default=300)
    ap.add_argument('--max-accounts', type=int, default=200)
    ap.add_argument('--per-account', type=int, default=12)
    args = ap.parse_args()
    CFG.update(port=args.port, interval=args.interval, max_accounts=args.max_accounts, per_account=args.per_account)
    # 启动先加载已有缓存，再后台刷新
    if os.path.exists(DATA_FILE):
        try:
            arts = json.load(open(DATA_FILE, encoding='utf-8'))
            acc_map = {}
            for x in arts:
                b = x.get('biz', '')
                if b not in acc_map:
                    acc_map[b] = {'biz': b, 'name': x.get('account', b), 'count': 0, 'fresh': False}
                acc_map[b]['count'] += 1
            with LOCK:
                STATE['articles'] = arts
                STATE['accounts'] = sorted(acc_map.values(), key=lambda a: a['name'])
                STATE['last_refresh'] = os.path.getmtime(DATA_FILE)
        except Exception:
            pass
    load_cred()
    threading.Thread(target=refresh_worker, daemon=True).start()
    threading.Thread(target=refresh_loop, daemon=True).start()
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(('127.0.0.1', CFG['port']), Handler) as httpd:
        print('破茧时间线服务: http://localhost:%d  (每%d秒刷新)' % (CFG['port'], CFG['interval']), flush=True)
        httpd.serve_forever()


if __name__ == '__main__':
    main()