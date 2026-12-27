# -*- coding: utf-8 -*-
"""破茧 engineConfig 守护：定时扫描微信 liteapp 配置，
发现 handleFinder/handleFinderLive 被腾讯配置推送翻回 true 时自动改回 false，
保证视频号始终走网页版（可注入下载按钮）。无窗口后台运行，随登录自启。
"""
import glob, json, os, time, datetime, shutil, socket

BASE = os.path.join(os.environ['APPDATA'], 'Tencent', 'xwechat', 'radium', 'users')
PATTERN = os.path.join(BASE, '*', 'xworker', 'liteapp', 'local', 'packages', '*', 'engineConfig', '*', 'dist', 'engineConfig.json')
HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, 'pojian_engine_guard.log')
INTERVAL = 30
LOCK_PORT = 2025  # 单实例锁：占用此端口表示守护已在运行


def log(msg):
    line = '[%s] %s' % (datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'), msg)
    try:
        with open(LOG, 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    except Exception:
        pass


def scan_and_fix():
    fixed = 0
    for f in glob.glob(PATTERN):
        try:
            d = json.load(open(f, encoding='utf-8'))
        except Exception:
            continue
        fs = d.get('featureSwitch')
        if not isinstance(fs, dict):
            continue
        if fs.get('handleFinder') is False and fs.get('handleFinderLive') is False:
            continue
        bak = f + '.bak-pojian'
        if not os.path.exists(bak):
            try:
                shutil.copy2(f, bak)
            except Exception:
                pass
        fs['handleFinder'] = False
        fs['handleFinderLive'] = False
        try:
            json.dump(d, open(f, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
            fixed += 1
            log('已关闭 handleFinder: ' + f)
        except Exception as e:
            log('写入失败 %s: %s' % (f, e))
    return fixed


def main():
    # 单实例锁：绑定锁端口，已被占用说明守护已在运行，直接退出
    lock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        lock.bind(('127.0.0.1', LOCK_PORT))
        lock.listen(1)
    except OSError:
        return
    log('守护启动，每 %d 秒扫描一次' % INTERVAL)
    while True:
        try:
            n = scan_and_fix()
            if n:
                log('本轮修正 %d 个配置（重启微信后生效）' % n)
        except Exception as e:
            log('扫描异常: %s' % e)
        time.sleep(INTERVAL)


if __name__ == '__main__':
    main()