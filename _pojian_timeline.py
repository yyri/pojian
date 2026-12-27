# -*- coding: utf-8 -*-
"""破茧公众号时间线：读取破茧捕获的文章凭证，逐号调 getmsg，全局按发布时间聚合。
用法: python _pojian_timeline.py [--probe pojian_credential_probe.log] [--per-account 10] [--max-accounts 30]
输出: _pojian_timeline.html / .json / .xml(RSS)
"""
import urllib.request, urllib.parse, json, datetime, time, html, os, sys, argparse

UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36 MicroMessenger/7.0.20.1781'

def extract_accounts(probe):
    accts = {}
    for line in open(probe, encoding='utf-8'):
        line = line.strip()
        if not line or '__biz=' not in line:
            continue
        q = urllib.parse.parse_qs(urllib.parse.urlparse(line).query)
        biz = q.get('__biz', [''])[0]
        key = q.get('key', [''])[0]
        if not biz or not key:
            continue
        accts[biz] = {  # 同一biz保留最新凭证
            'biz': biz, 'key': key,
            'uin': q.get('uin', [''])[0],
            'pass_ticket': q.get('pass_ticket', [''])[0],
        }
    return list(accts.values())

def getmsg(a, count=10):
    params = {'action': 'getmsg', '__biz': a['biz'], 'uin': a['uin'], 'key': a['key'],
              'pass_ticket': a['pass_ticket'], 'wxtoken': '', 'x5': '0',
              'count': str(count), 'offset': '0', 'f': 'json'}
    api = 'https://mp.weixin.qq.com/mp/profile_ext?' + urllib.parse.urlencode(params)
    ref = {'action': 'home', '__biz': a['biz'], 'scene': '124', 'uin': a['uin'], 'key': a['key'],
           'devicetype': 'UnifiedPCWindows', 'version': 'f2541022', 'lang': 'zh_CN',
           'a8scene': '1', 'acctmode': '0', 'pass_ticket': a['pass_ticket']}
    req = urllib.request.Request(api, headers={
        'User-Agent': UA, 'Accept': 'application/json',
        'Referer': 'https://mp.weixin.qq.com/mp/profile_ext?' + urllib.parse.urlencode(ref)})
    d = json.load(urllib.request.urlopen(req, timeout=30))
    if d.get('ret') != 0:
        return None, 'ret=%s %s' % (d.get('ret'), d.get('errmsg'))
    gml = d.get('general_msg_list', '')
    if isinstance(gml, str):
        gml = json.loads(gml) if gml else {}
    arts = []
    for it in gml.get('list', []):
        comm = it.get('comm_msg_info', {})
        ext = it.get('app_msg_ext_info', {})
        if not ext.get('title'):
            continue
        push_id = comm.get('id', 0)
        main_title = ext.get('title', '')
        main_url = ext.get('content_url', '').replace('&amp;', '&')
        arts.append({'title': main_title, 'digest': ext.get('digest', ''),
                     'url': main_url,
                     'cover': ext.get('cover', ''), 'time': comm.get('datetime', 0),
                     'biz': a['biz'], 'role': 'main', 'push_id': push_id, 'main_title': main_title,
                     'show_type': ext.get('item_show_type', 0), 'copyright': ext.get('copyright_stat', 0)})
        for sub in ext.get('multi_app_msg_item_list', []):
            if sub.get('title'):
                arts.append({'title': sub.get('title', ''), 'digest': sub.get('digest', ''),
                             'url': sub.get('content_url', '').replace('&amp;', '&'),
                             'cover': sub.get('cover', ''), 'time': comm.get('datetime', 0),
                             'biz': a['biz'], 'role': 'sub', 'push_id': push_id, 'main_title': main_title,
                             'show_type': sub.get('item_show_type', ext.get('item_show_type', 0)),
                             'copyright': sub.get('copyright_stat', ext.get('copyright_stat', 0))})
    return arts, None

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--probe', default='pojian_credential_probe.log')
    ap.add_argument('--per-account', type=int, default=10)
    ap.add_argument('--max-accounts', type=int, default=30)
    ap.add_argument('--out', default='_pojian_timeline')
    args = ap.parse_args()
    if not os.path.exists(args.probe):
        print('NO_PROBE: 无凭证日志', args.probe); sys.exit(2)
    accts = extract_accounts(args.probe)
    print('捕获到 %d 个公众号凭证，本次取前 %d 个' % (len(accts), min(args.max_accounts, len(accts))))
    all_arts, names = [], {}
    for i, a in enumerate(accts[:args.max_accounts], 1):
        try:
            arts, err = getmsg(a, args.per_account)
        except Exception as e:
            arts, err = None, str(e)[:80]
        if err:
            print('  [%d] %s 失败: %s' % (i, a['biz'][:14], err)); time.sleep(1); continue
        for x in arts:
            x['account'] = a['biz']
        all_arts.extend(arts)
        print('  [%d] %s: %d 篇' % (i, a['biz'][:14], len(arts)))
        time.sleep(1.2)
    all_arts.sort(key=lambda x: x.get('time', 0), reverse=True)
    print('\n聚合 %d 篇，全局时间倒序。最新12篇:' % len(all_arts))
    for x in all_arts[:12]:
        ts = datetime.datetime.fromtimestamp(x['time']).strftime('%m-%d %H:%M') if x.get('time') else '?'
        print('  [%s] %s' % (ts, x['title'][:50]))
    json.dump(all_arts, open(args.out + '.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
    rows = []
    for x in all_arts:
        ts = datetime.datetime.fromtimestamp(x['time']).strftime('%Y-%m-%d %H:%M') if x.get('time') else '?'
        t = html.escape(x['title'])
        tc = '<a href="%s" target="_blank">%s</a>' % (html.escape(x['url']), t) if x.get('url') else t
        rows.append('<tr><td>%s</td><td>%s</td></tr>' % (ts, tc))
    open(args.out + '.html', 'w', encoding='utf-8').write(
        '<!DOCTYPE html><html><head><meta charset="utf-8"><title>破茧公众号时间线</title>'
        '<style>body{font-family:sans-serif;margin:24px;max-width:900px}table{border-collapse:collapse;width:100%%}'
        'td,th{border:1px solid #ddd;padding:7px 12px;text-align:left;font-size:14px}th{background:#f5f5f5}'
        'tr:nth-child(even){background:#fafafa}a{color:#07c160;text-decoration:none}</style></head><body>'
        '<h2>破茧公众号时间线（全局按发布时间倒序，%d篇）</h2>'
        '<table><tr><th width="150">发布时间</th><th>标题</th></tr>%s</table></body></html>' % (len(all_arts), ''.join(rows)))
    items = []
    for x in all_arts:
        ts = datetime.datetime.fromtimestamp(x['time']).strftime('%a, %d %b %Y %H:%M:%S +0800') if x.get('time') else ''
        items.append('<item><title>%s</title><link>%s</link><description>%s</description><pubDate>%s</pubDate></item>' % (
            html.escape(x['title']), html.escape(x.get('url', '')), html.escape(x.get('digest', '')[:200]), ts))
    open(args.out + '.xml', 'w', encoding='utf-8').write(
        '<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>破茧公众号时间线</title>'
        '<link>https://mp.weixin.qq.com</link><description>全局按发布时间</description>%s</channel></rss>' % ''.join(items))
    print('\n输出: %s.html / .json / .xml' % args.out)

if __name__ == '__main__':
    main()