# -*- coding: utf-8 -*-
"""CreatorWatch —— B站/抖音博主更新提醒（本地小工具）

启动：python app.py  然后浏览器打开 http://127.0.0.1:5151
"""
import argparse
import atexit
import json
import os
import random
import subprocess
import sys
import threading
import time
import traceback
import uuid
import webbrowser

from flask import Flask, jsonify, render_template, request

import fetchers
import notify
import store

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROFILE_DIR = os.path.join(BASE_DIR, "browser_profile")
LOCK_PATH = os.path.join(BASE_DIR, ".instance")
LOGIN_STATUS = os.path.join(BASE_DIR, ".login_status")

app = Flask(__name__)
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.jinja_env.auto_reload = True
_check_lock = threading.Lock()
_wake = threading.Event()
_login_active = threading.Event()  # 登录窗口开着时暂停后台检查，避免抢浏览器配置


# ---------------------------------------------------------------- 工具函数
def _pid_alive(pid):
    pid = int(pid or 0)
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes

            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
            if handle:
                ctypes.windll.kernel32.CloseHandle(handle)
                return True
            return False
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def acquire_instance_lock():
    """只允许一个实例运行；第二个实例直接打开已有页面，避免两个进程互相覆盖配置"""
    for _ in range(3):
        try:
            fd = os.open(LOCK_PATH, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            atexit.register(release_instance_lock)
            return True
        except OSError:
            try:
                with open(LOCK_PATH, "r", encoding="utf-8") as f:
                    pid = (f.read() or "").strip()
            except Exception:
                pid = "0"
            if _pid_alive(pid):
                return False
            try:
                os.remove(LOCK_PATH)
            except Exception:
                return False
    return False


def release_instance_lock():
    try:
        os.remove(LOCK_PATH)
    except Exception:
        pass


def _sub_state(sub):
    return {
        "id": sub["id"],
        "platform": sub["platform"],
        "key": sub["key"],
        "name": sub.get("name") or sub["key"],
        "enabled": sub.get("enabled", True),
        "url": sub.get("url", ""),
        "last_check": sub.get("last_check", 0),
        "last_new": sub.get("last_new", 0),
        "last_new_title": sub.get("last_new_title", ""),
        "error": sub.get("error", ""),
        "baseline": sub.get("baseline", False),
        "count": sub.get("count", 0),
    }


def _fetch(sub):
    p = sub["platform"]
    if p == "bilibili":
        try:
            return fetchers.fetch_bilibili(sub["key"])
        except fetchers.NeedBrowser as e:
            store.add_log("[%s] %s" % (sub["name"], e), "warn")
            return fetchers.scrape_bilibili_videos(sub["key"], PROFILE_DIR)
    if p == "douyin":
        return fetchers.fetch_douyin(sub["key"], PROFILE_DIR)
    if p == "xiaohongshu":
        return fetchers.fetch_xhs(sub["key"], PROFILE_DIR)
    if p == "mock":
        return fetchers.fetch_mock(sub["key"])
    raise fetchers.FetchError("未知平台：%s" % p)


def _check_one(sub):
    cfg = store.load_config()
    try:
        items = _fetch(sub)
    except Exception as e:
        sub["error"] = str(e)[:300]
        sub["last_check"] = int(time.time())
        store.add_log("[%s] 抓取失败：%s" % (sub["name"], e), "warn")
        return 0

    sub["error"] = ""
    sub["last_check"] = int(time.time())
    sub["count"] = sub.get("count", 0) + 1

    known = store.known_ids(sub["id"])
    fresh = [i for i in items if i["id"] not in known]

    if sub["platform"] in ("douyin", "xiaohongshu") and sub.get("name") == sub["key"]:
        # 之前没登录/没抓到昵称，名字还是那串 ID，这里补上
        try:
            if sub["platform"] == "douyin":
                info = fetchers.fetch_douyin_profile(sub["key"], PROFILE_DIR)
                label = "抖音"
            else:
                info = fetchers.fetch_xhs_profile(sub["key"], PROFILE_DIR)
                label = "小红书"
            if info.get("name"):
                sub["name"] = info["name"]
                store.add_log("已识别%s博主：%s" % (label, info["name"]))
        except Exception:
            pass

    if not sub.get("baseline"):
        # 首次只做基线，不推送，避免一上来刷一屏历史作品
        store.save_items(sub["id"], items, pushed=True)
        sub["baseline"] = True
        store.add_log("[%s] 建立基线，共 %d 条历史作品" % (sub["name"], len(items)))
        return 0

    new_items = sorted(fresh, key=lambda x: x.get("ts", 0))
    pushed = 0
    channels_missing = True
    for it in new_items[:5]:
        title = it.get("title") or "（无标题）"
        body = "%s 更新了：%s" % (sub["name"], title)
        platform_name = {"bilibili": "B站", "douyin": "抖音", "xiaohongshu": "小红书"}.get(sub["platform"], "示例")
        ok, _errs = notify.notify_all(
            cfg, "【%s】%s" % (platform_name, sub["name"]), body, it.get("url", ""), logger=store.add_log
        )
        if ok:
            channels_missing = False
        store.save_items(sub["id"], [it], pushed=True)
        pushed += 1
        sub["last_new"] = it.get("ts") or int(time.time())
        sub["last_new_title"] = title
    if new_items:
        if channels_missing:
            store.add_log("[%s] 发现 %d 条更新，但还没配置通知通道，只记录了没推送" % (sub["name"], len(new_items)), "warn")
        else:
            store.add_log("[%s] 发现 %d 条更新，已推送 %d 条" % (sub["name"], len(new_items), pushed))
    return pushed


def check_all(only_id=None):
    """检查订阅。指定单个博主时会排队等锁，保证“刚添加的博主”一定能马上建基线"""
    if only_id:
        got = _check_lock.acquire(timeout=120)
        if not got:
            return {"ok": False, "msg": "上一次检查还没结束，稍后再试"}
    else:
        if not _check_lock.acquire(blocking=False):
            return {"ok": False, "msg": "正在检查中，稍等"}
    cfg = store.load_config()
    total = 0
    try:
        # 整轮检查共用一个浏览器，退出时在本线程关掉（Playwright 不能跨线程复用）
        with fetchers.browser_session():
            for sub in cfg["subs"]:
                if only_id and sub["id"] != only_id:
                    continue
                if not sub.get("enabled", True):
                    continue
                if _login_active.is_set() and sub.get("platform") in ("douyin", "xiaohongshu"):
                    # 登录窗口占着浏览器配置目录，这两条先跳过，B站不受影响
                    if only_id:
                        return {"ok": False, "msg": "登录窗口开着，先在窗口里扫码登录，关掉窗口后再点检查"}
                    continue
                try:
                    total += _check_one(sub)
                except Exception:
                    store.add_log("检查异常：%s" % traceback.format_exc(limit=2), "error")
    finally:
        store.update_subs(cfg["subs"])
        _check_lock.release()
    return {"ok": True, "pushed": total}


def _loop():
    while True:
        cfg = store.load_config()
        minutes = max(1, int(cfg.get("interval_minutes", 10)))
        wait = minutes * 60
        # 还没建好基线的订阅如果失败了，3 分钟后再试一次，别让人干等一个周期
        if any(s.get("enabled", True) and s.get("error") and not s.get("baseline") for s in cfg["subs"]):
            wait = min(wait, 180)
        if cfg.get("jitter", True):
            wait += random.randint(-int(wait * 0.15), int(wait * 0.15))
        _wake.wait(timeout=max(60, wait))
        _wake.clear()
        try:
            check_all()
        except Exception:
            store.add_log("轮询异常：%s" % traceback.format_exc(limit=2), "error")


# -------------------------------------------------------------------- 路由
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/state")
def api_state():
    cfg = store.load_config()
    subs = [_sub_state(s) for s in cfg["subs"]]
    for s, raw in zip(subs, cfg["subs"]):
        s["recent"] = store.latest_items(raw["id"], 5)
    settings = {
        "interval_minutes": cfg.get("interval_minutes", 10),
        "jitter": cfg.get("jitter", True),
        "notify": cfg.get("notify", {}),
    }
    return jsonify({"subs": subs, "settings": settings, "logs": store.get_logs(80)})


@app.route("/api/subs", methods=["POST"])
def api_add_sub():
    body = request.get_json(force=True) or {}
    platform = (body.get("platform") or "").strip()
    text = (body.get("input") or "").strip()
    name = (body.get("name") or "").strip()
    if platform not in ("bilibili", "douyin", "xiaohongshu", "mock"):
        return jsonify({"ok": False, "msg": "平台不对"}), 400
    if platform == "mock":
        key = "mock"
    elif platform == "bilibili":
        key = fetchers.parse_bili_uid(text)
        if not key:
            return jsonify({"ok": False, "msg": "没识别出B站UID，请粘贴 space.bilibili.com/数字 这样的链接"}), 400
    elif platform == "xiaohongshu":
        key = fetchers.parse_xhs_user(text)
        if not key:
            return jsonify({"ok": False, "msg": "没识别出小红书主页，请粘贴 xiaohongshu.com/user/profile/… 链接"}), 400
        if key.startswith("SHORT:"):
            try:
                key = fetchers.resolve_xhs_short(key[6:])
            except fetchers.FetchError as e:
                return jsonify({"ok": False, "msg": str(e)}), 400
    else:
        key = fetchers.parse_douyin_secuid(text)
        if not key:
            return jsonify({"ok": False, "msg": "没识别出抖音主页，请粘贴 douyin.com/user/MS4... 链接"}), 400
        if key.startswith("SHORT:"):
            try:
                key = fetchers.resolve_douyin_short(key[6:])
            except fetchers.FetchError as e:
                return jsonify({"ok": False, "msg": str(e)}), 400

    cfg = store.load_config()
    if any(s["platform"] == platform and s["key"] == key for s in cfg["subs"]):
        return jsonify({"ok": False, "msg": "这个博主已经在列表里了"}), 400

    if not name:
        try:
            if platform == "bilibili":
                name = (fetchers.fetch_bilibili_profile(key) or {}).get("name", "")
            # 抖音/小红书的昵称要开浏览器，放到后台检查里补，别卡住这个请求
        except Exception:
            name = ""

    sub = {
        "id": uuid.uuid4().hex[:10],
        "platform": platform,
        "key": key,
        "name": name or key,
        "url": ("https://space.bilibili.com/%s" % key) if platform == "bilibili"
        else ("https://www.douyin.com/user/%s" % key if platform == "douyin"
              else ("https://www.xiaohongshu.com/user/profile/%s" % key if platform == "xiaohongshu" else "")),
        "enabled": True,
        "baseline": False,
        "last_check": 0,
        "last_new": 0,
        "last_new_title": "",
        "error": "",
        "count": 0,
    }
    cfg["subs"].append(sub)
    store.save_config(cfg)
    store.add_log("新订阅：[%s] %s" % (platform, sub["name"]))
    threading.Thread(target=check_all, kwargs={"only_id": sub["id"]}, daemon=True).start()
    return jsonify({"ok": True, "id": sub["id"]})


@app.route("/api/subs/<sid>", methods=["DELETE"])
def api_del_sub(sid):
    cfg = store.load_config()
    cfg["subs"] = [s for s in cfg["subs"] if s["id"] != sid]
    store.save_config(cfg)
    return jsonify({"ok": True})


@app.route("/api/subs/<sid>/toggle", methods=["POST"])
def api_toggle(sid):
    cfg = store.load_config()
    for s in cfg["subs"]:
        if s["id"] == sid:
            s["enabled"] = not s.get("enabled", True)
    store.save_config(cfg)
    return jsonify({"ok": True})


@app.route("/api/subs/<sid>/check", methods=["POST"])
def api_check_one(sid):
    threading.Thread(target=check_all, kwargs={"only_id": sid}, daemon=True).start()
    return jsonify({"ok": True})


@app.route("/api/check", methods=["POST"])
def api_check():
    threading.Thread(target=check_all, daemon=True).start()
    return jsonify({"ok": True})


@app.route("/api/settings", methods=["POST"])
def api_settings():
    body = request.get_json(force=True) or {}
    cfg = store.load_config()
    if "interval_minutes" in body:
        cfg["interval_minutes"] = max(1, int(body["interval_minutes"]))
    if "jitter" in body:
        cfg["jitter"] = bool(body["jitter"])
    if "notify" in body:
        for k, v in (body["notify"] or {}).items():
            if k in cfg["notify"]:
                cfg["notify"][k] = v if isinstance(v, bool) else (v or "").strip()
    store.save_config(cfg)
    _wake.set()
    store.add_log("设置已保存")
    return jsonify({"ok": True})


@app.route("/api/test_notify", methods=["POST"])
def api_test_notify():
    cfg = store.load_config()
    ok, errs = notify.notify_all(
        cfg,
        "CreatorWatch 测试",
        "这是一条测试通知，收到说明通道配好了。",
        "https://www.bilibili.com",
        logger=store.add_log,
    )
    return jsonify({"ok": bool(ok), "channels": ok, "errors": errs, "msg": "、".join(ok) if ok else "没有成功的通道，检查配置"})


def _login_window_alive():
    """屏幕上是不是已经有一个用本工具配置目录的 Chrome 在跑（登录窗口）"""
    try:
        import psutil
    except ImportError:
        return True  # 判断不了就当它还活着，别误清状态
    for p in psutil.process_iter(["name", "cmdline"]):
        try:
            if (p.info.get("name") or "").lower() != "chrome.exe":
                continue
            cmd = " ".join(p.info.get("cmdline") or [])
            # 后台检查用的无头浏览器也用这个配置目录，要排除掉；
            # Chrome 的渲染子进程命令行里带 --type=，它们不算“窗口”
            if "browser_profile" in cmd and "--headless" not in cmd and "--type=" not in cmd:
                return True
        except Exception:
            continue
    return False


def _login_pid_alive():
    """登录脚本自己写的 pid 文件，比扫窗口更可靠"""
    try:
        with open(os.path.join(BASE_DIR, ".login.pid"), "r", encoding="utf-8") as f:
            pid = int((f.read() or "0").strip() or 0)
        if not pid:
            return False
        import psutil
        return psutil.pid_exists(pid)
    except Exception:
        return False


def _focus_login_window():
    """把登录窗口顶到最前面，别让它藏在后面"""
    try:
        import ctypes

        user32 = ctypes.windll.user32
        found = []

        def _cb(hwnd, lparam):
            try:
                if not user32.IsWindowVisible(hwnd):
                    return True
                n = user32.GetWindowTextLengthW(hwnd)
                if n <= 0:
                    return True
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                title = buf.value
                if "Google Chrome" in title and ("抖音" in title or "哔哩哔哩" in title or "小红书" in title):
                    found.append(hwnd)
            except Exception:
                pass
            return True

        user32.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(_cb), 0)
        if found:
            user32.ShowWindow(found[0], 9)  # SW_RESTORE
            user32.SetForegroundWindow(found[0])
    except Exception:
        pass


@app.route("/api/login", methods=["POST"])
@app.route("/api/douyin/login", methods=["POST"])
def api_douyin_login():
    """打开一个可见浏览器窗口，登录 B站 / 抖音 各一次，登录态会保存在 browser_profile 里"""
    script = os.path.join(BASE_DIR, "login_douyin.py")
    if not os.path.exists(script):
        return jsonify({"ok": False, "msg": "缺少 login_douyin.py"}), 400
    if _login_active.is_set() or _login_window_alive():
        alive = _login_window_alive()
        if _login_active.is_set() and not alive:
            # 窗口已经被关掉/崩掉了，但状态没清干净，这里清一下重新开
            _login_active.clear()
        else:
            _focus_login_window()
            return jsonify({"ok": True, "msg": "登录窗口已经开着了，可能被别的窗口挡住——去任务栏找 Chrome 窗口登录，登录完关掉它"})

    if _login_pid_alive():
        _login_active.set()
        threading.Thread(target=_watch_login, daemon=True).start()
        _focus_login_window()
        return jsonify({"ok": True, "msg": "登录窗口已经开着了（可能藏在任务栏），登录完关掉它"})

    try:
        os.remove(LOGIN_STATUS)
    except Exception:
        pass
    _login_active.set()

    # 等正在跑的检查结束，再放掉后台那个无头浏览器，
    # 否则配置目录被占用，登录窗口起不来
    got = _check_lock.acquire(timeout=20)
    try:
        try:
            fetchers.close_browser()
        except Exception:
            pass
        time.sleep(0.8)
    finally:
        if got:
            _check_lock.release()

    subprocess.Popen([sys.executable, script], cwd=BASE_DIR)

    # 最多等 20 秒，看登录脚本有没有真的把窗口拉起来
    info = None
    deadline = time.time() + 20
    while time.time() < deadline:
        time.sleep(0.6)
        try:
            with open(LOGIN_STATUS, "r", encoding="utf-8") as f:
                info = json.load(f)
        except Exception:
            info = None
        if info and info.get("state") in ("ready", "failed"):
            break

    if info and info.get("state") == "ready":
        threading.Thread(target=_watch_login, daemon=True).start()
        _focus_login_window()
        store.add_log("登录窗口已打开")
        return jsonify({"ok": True, "msg": "登录窗口已打开，去弹窗里扫码登录 B站 / 抖音 / 小红书，登录完关掉窗口"})

    _login_active.clear()
    msg = "登录窗口没起来"
    if info and info.get("msg"):
        msg = "登录窗口没起来：%s" % info["msg"]
    store.add_log(msg, "warn")
    return jsonify({"ok": False, "msg": msg})


def _watch_login():
    """等用户关掉登录窗口，再恢复后台检查"""
    deadline = time.time() + 1800
    dead = 0
    while time.time() < deadline:
        time.sleep(8)
        try:
            with open(LOGIN_STATUS, "r", encoding="utf-8") as f:
                info = json.load(f)
        except Exception:
            info = None
        if info and info.get("state") == "closed":
            break
        if not _login_window_alive():
            # 窗口可能被任务管理器关掉了，连续三次看不到就算关掉
            dead += 1
            if dead >= 3:
                break
        else:
            dead = 0
    _login_active.clear()
    try:
        os.remove(LOGIN_STATUS)
    except Exception:
        pass
    store.add_log("登录窗口已关闭，后台检查恢复")


def _already_running(port):
    """判断这个端口上是不是已经有 CreatorWatch 在跑（避免重复双击开两个）"""
    try:
        import requests

        r = requests.get("http://127.0.0.1:%d/api/state" % port, timeout=2)
        return r.ok and "subs" in (r.json() or {})
    except Exception:
        return False


def _open_browser_later(port):
    time.sleep(2)
    try:
        webbrowser.open("http://127.0.0.1:%d" % port)
    except Exception:
        pass


def _backfill_names():
    """把还显示成一长串 ID 的抖音/小红书博主，补成真实昵称"""
    try:
        cfg = store.load_config()
        changed = False
        with fetchers.browser_session():
            for sub in cfg["subs"]:
                if sub["platform"] not in ("douyin", "xiaohongshu") or sub.get("name") != sub["key"]:
                    continue
                try:
                    if sub["platform"] == "douyin":
                        info = fetchers.fetch_douyin_profile(sub["key"], PROFILE_DIR)
                        label = "抖音"
                    else:
                        info = fetchers.fetch_xhs_profile(sub["key"], PROFILE_DIR)
                        label = "小红书"
                except Exception:
                    info = {}
                if info.get("name"):
                    sub["name"] = info["name"]
                    changed = True
                    store.add_log("已识别%s博主：%s" % (label, info["name"]))
        if changed:
            store.update_subs(cfg["subs"])
    except Exception:
        store.add_log("补昵称失败：%s" % traceback.format_exc(limit=2), "warn")


def _warm_start():
    """开机后先把从没检查过的订阅跑一遍，不用干等一个轮询周期"""
    time.sleep(12)
    try:
        _backfill_names()
    except Exception:
        pass
    cfg = store.load_config()
    for sub in cfg["subs"]:
        if sub.get("enabled", True) and not sub.get("last_check"):
            check_all(only_id=sub["id"])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=5151)
    ap.add_argument("--no-scheduler", action="store_true")
    ap.add_argument("--open", action="store_true", help="启动后自动打开浏览器")
    args = ap.parse_args()

    if not acquire_instance_lock():
        print("CreatorWatch 已经在运行： http://127.0.0.1:%d （不再开第二个，避免重复提醒）" % args.port)
        if args.open:
            webbrowser.open("http://127.0.0.1:%d" % args.port)
        sys.exit(0)

    if _already_running(args.port):
        print("CreatorWatch 已经在运行： http://127.0.0.1:%d" % args.port)
        if args.open:
            webbrowser.open("http://127.0.0.1:%d" % args.port)
        sys.exit(0)

    os.makedirs(PROFILE_DIR, exist_ok=True)
    if not os.path.exists(store.CONFIG_PATH):
        store.save_config(store.DEFAULT_CONFIG)
    store.add_log("CreatorWatch 启动")

    # 如果重启时登录窗口还开着（用户正在扫码），先当作“登录中”，别去抢浏览器配置
    try:
        if _login_window_alive():
            _login_active.set()
            threading.Thread(target=_watch_login, daemon=True).start()
            store.add_log("检测到登录窗口开着，等它关闭后再恢复检查")
    except Exception:
        pass

    if args.open:
        threading.Thread(target=_open_browser_later, args=(args.port,), daemon=True).start()

    if not args.no_scheduler:
        threading.Thread(target=_loop, daemon=True).start()
    threading.Thread(target=_warm_start, daemon=True).start()

    print("CreatorWatch 已启动： http://127.0.0.1:%d" % args.port)
    try:
        app.run(host="127.0.0.1", port=args.port, debug=False, threaded=True)
    except OSError as e:
        print("启动失败：端口 %d 打不开（%s）。可能被别的软件占了，换个端口：python app.py --port 5152" % (args.port, e))
        sys.exit(1)

