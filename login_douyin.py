# -*- coding: utf-8 -*-
"""登录助手：打开一个可见的 Chrome 窗口（B站 + 抖音 两个标签页）

在窗口里登录一次，登录态就保存在 browser_profile 目录，
之后后台检查会直接复用，不用反复扫码。

会把进度写进 .login_status，网页那边据此判断“窗口到底起没起来”。
"""
import json
import os
import time

from playwright.sync_api import sync_playwright

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROFILE_DIR = os.path.join(BASE_DIR, "browser_profile")
STATUS_PATH = os.path.join(BASE_DIR, ".login_status")
PID_PATH = os.path.join(BASE_DIR, ".login.pid")
CHANNELS = ("chrome", "msedge", None)


def _pid_alive(pid):
    try:
        import psutil
        return psutil.pid_exists(pid)
    except Exception:
        return False


def _owned_by_other():
    """同一时间只允许一个登录窗口，否则多个进程抢同一个配置目录会全失败"""
    try:
        with open(PID_PATH, "r", encoding="utf-8") as f:
            pid = int((f.read() or "0").strip() or 0)
    except Exception:
        return False
    return pid and pid != os.getpid() and _pid_alive(pid)


def _write_pid():
    try:
        with open(PID_PATH, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    except Exception:
        pass


def _clear_pid():
    try:
        with open(PID_PATH, "r", encoding="utf-8") as f:
            if (f.read() or "").strip() == str(os.getpid()):
                os.remove(PID_PATH)
    except Exception:
        pass


def _status(state, msg=""):
    try:
        with open(STATUS_PATH, "w", encoding="utf-8") as f:
            json.dump({"state": state, "msg": msg, "ts": int(time.time())}, f, ensure_ascii=False)
    except Exception:
        pass


def main():
    if _owned_by_other():
        print("已经有另一个登录窗口在开着，这次不再重复打开")
        _status("ready")
        return
    _write_pid()
    _status("starting")
    os.makedirs(PROFILE_DIR, exist_ok=True)
    print("=" * 46)
    print(" 正在打开浏览器窗口……")
    print(" 请在里面登录 B站 / 抖音 / 小红书（扫码）")
    print(" 登录完直接把整个窗口关掉，登录态会自动保存")
    print("=" * 46)

    try:
        with sync_playwright() as p:
            ctx = None
            last_err = None
            for attempt in range(8):
                for channel in CHANNELS:
                    try:
                        kwargs = dict(
                            user_data_dir=PROFILE_DIR,
                            headless=False,
                            viewport={"width": 1366, "height": 900},
                            locale="zh-CN",
                            args=[
                                "--disable-blink-features=AutomationControlled",
                                "--window-position=80,50",
                                "--window-size=1400,940",
                                "--no-first-run",
                                "--no-default-browser-check",
                            ],
                        )
                        if channel:
                            kwargs["channel"] = channel
                        ctx = p.chromium.launch_persistent_context(**kwargs)
                        break
                    except Exception as e:
                        last_err = e
                        ctx = None
                if ctx is not None:
                    break
                # 后台浏览器刚关，配置目录可能还被占用一会儿，等一等再试
                time.sleep(2)

            if ctx is None:
                msg = str(last_err)[:220]
                print("浏览器启动失败：%s" % msg)
                print("提示：先关掉任务管理器里残留的 chrome.exe，或重启一下这个工具再点登录")
                _status("failed", msg)
                time.sleep(5)
                return

            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            try:
                page.goto("https://www.bilibili.com/", timeout=45000, wait_until="domcontentloaded")
                page2 = ctx.new_page()
                page2.goto("https://www.douyin.com/", timeout=45000, wait_until="domcontentloaded")
                page3 = ctx.new_page()
                page3.goto("https://www.xiaohongshu.com/explore", timeout=45000, wait_until="domcontentloaded")
            except Exception as e:
                print("页面加载慢或失败：%s" % str(e)[:140])

            try:
                page2.bring_to_front()  # 抖音放在前面，先扫码登录抖音
            except Exception:
                pass
            # 窗口真的起来了，通知网页端
            _status("ready")
            print("窗口已打开，登录完请关掉本窗口。")

            while True:
                time.sleep(1)
                try:
                    if not ctx.pages:
                        break
                except Exception:
                    break

        print("窗口已关闭，登录态已保存。回到网页点「检查」就能用了。")
    finally:
        _status("closed")
        _clear_pid()


if __name__ == "__main__":
    main()

