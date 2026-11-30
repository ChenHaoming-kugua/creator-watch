# -*- coding: utf-8 -*-
"""抓取层

B站：官方接口优先；接口被风控（412 / -352）时改用本机真实 Chrome 打开投稿页解析
抖音：本机真实 Chrome 打开主页解析（需先在工具里扫码登录一次）
另附示例源，用来验证推送通道
"""
import contextlib
import hashlib
import os
import random
import re
import threading
import time
import urllib.parse

import requests

UA_DESKTOP = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
UA_MOBILE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)
HEADERS = {
    "User-Agent": UA_DESKTOP,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9",
}

MIXIN_TABLE = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
    33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40,
    61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62,
    11, 36, 20, 34, 44, 52,
]


class FetchError(Exception):
    """抓取失败"""


class NeedBrowser(FetchError):
    """接口被风控，需要浏览器兜底"""


# ---------------------------------------------------------------- B站 接口
APP_KEY = "1d8b6e7d45233436"
APP_SEC = "560c52ccd288fed045859ed18bffd973"
APP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 BiliDroid/6.18.0 (bbcallen@gmail.com) os/android model/Android SDK built for x86 "
        "mobi_app/android build/6180000 channel/master innerVer/6180000 osVer/9 level/16 network/2"
    ),
    "Accept": "application/json",
}


def _app_sign(params):
    q = urllib.parse.urlencode(sorted(params.items()))
    return q + "&sign=" + hashlib.md5((q + APP_SEC).encode()).hexdigest()


def _app_params(uid, **extra):
    p = {
        "appkey": APP_KEY,
        "build": "6180000",
        "c_locale": "zh_CN",
        "channel": "0",
        "mobi_app": "android",
        "platform": "android",
        "ts": str(int(time.time())),
        "vmid": str(uid),
    }
    p.update(extra)
    return p


def fetch_bilibili_app(uid, limit=20):
    """客户端接口：不用登录、不走 wbi，实测比网页接口稳得多"""
    params = _app_params(uid, pn="1", ps=str(max(limit, 20)), order="pubdate")
    url = "https://app.bilibili.com/x/v2/space/archive?" + _app_sign(params)
    try:
        r = requests.get(url, headers=APP_HEADERS, timeout=12)
    except Exception as e:
        raise FetchError("B站客户端接口请求失败：%s" % e)
    try:
        data = r.json()
    except Exception:
        raise FetchError("B站客户端接口返回异常（%s）" % r.status_code)
    if data.get("code") != 0:
        raise FetchError("B站客户端接口返回 %s %s" % (data.get("code"), data.get("message")))

    d = data.get("data") or {}
    raw = d.get("item") or d.get("items") or d.get("archives") or []
    items = []
    for v in raw:
        bvid = v.get("bvid") or ""
        items.append(
            {
                "id": bvid or str(v.get("aid") or v.get("param") or ""),
                "title": v.get("title", ""),
                "url": "https://www.bilibili.com/video/%s" % bvid,
                "ts": int(v.get("ctime") or v.get("pubdate") or v.get("created") or time.time()),
            }
        )
    return items


_bili_lock = threading.Lock()
_bili_session = None
_bili_key = None
_bili_key_ts = 0.0
WBI_TTL = 1800  # wbi 密钥半小时刷新一次


def _bili_get_session(force=False):
    global _bili_session, _bili_key, _bili_key_ts

    with _bili_lock:
        now = time.time()
        if _bili_session is not None and not force and (now - _bili_key_ts) < WBI_TTL:
            return _bili_session, _bili_key

        s = requests.Session()
        s.headers.update(HEADERS)
        s.headers["Referer"] = "https://www.bilibili.com/"
        s.headers["Origin"] = "https://www.bilibili.com"
        key = None
        try:
            spi = s.get("https://api.bilibili.com/x/frontend/finger/spi", timeout=10).json()
            s.cookies.set("buvid3", spi["data"]["b_3"], domain=".bilibili.com")
            s.cookies.set("buvid4", spi["data"]["b_4"], domain=".bilibili.com")
        except Exception:
            pass
        try:
            nav = s.get("https://api.bilibili.com/x/web-interface/nav", timeout=10).json()
            img = nav["data"]["wbi_img"]["img_url"].rsplit("/", 1)[-1].split(".")[0]
            sub = nav["data"]["wbi_img"]["sub_url"].rsplit("/", 1)[-1].split(".")[0]
            raw = img + sub
            key = "".join(raw[i] for i in MIXIN_TABLE)[:32]
            _bili_key_ts = now
        except Exception:
            key = None
        _bili_session, _bili_key = s, key
        return s, key


def _wbi_sign(params, key):
    params = dict(params)
    params["wts"] = int(time.time())
    clean = {k: "".join(ch for ch in str(v) if ch not in "!'()*") for k, v in params.items()}
    q = urllib.parse.urlencode(sorted(clean.items()))
    if not key:
        return q
    w = hashlib.md5((q + key).encode()).hexdigest()
    return q + "&w_rid=" + w


def parse_bili_uid(text):
    text = (text or "").strip()
    m = re.search(r"space\.bilibili\.com/(\d+)", text)
    if m:
        return m.group(1)
    m = re.search(r"(?:uid|mid)\s*[:：]?\s*(\d+)", text, re.I)
    if m:
        return m.group(1)
    if text.isdigit():
        return text
    return None


def fetch_bilibili(uid, limit=15):
    """优先走客户端接口（稳、快、不吃风控），不行再试网页接口"""
    try:
        items = fetch_bilibili_app(uid, limit)
        return items
    except Exception as e:
        app_err = str(e)[:120]

    try:
        return fetch_bilibili_web(uid, limit)
    except NeedBrowser:
        raise NeedBrowser("B站接口没给数据（%s），改用浏览器抓取" % app_err)
    except FetchError as e:
        raise FetchError("%s；网页接口：%s" % (app_err, e))


def fetch_bilibili_web(uid, limit=15):
    """网页版 wbi 接口，被风控时抛 NeedBrowser"""
    s, key = _bili_get_session()
    params = {
        "mid": uid,
        "ps": limit,
        "pn": 1,
        "order": "pubdate",
        "platform": "web",
        "web_location": "1550101",
    }
    url = "https://api.bilibili.com/x/space/wbi/arc/search?" + _wbi_sign(params, key)
    try:
        r = s.get(url, timeout=12)
    except Exception as e:
        raise FetchError("B站请求失败：%s" % e)

    if r.status_code == 412 or not r.text.strip().startswith("{"):
        raise NeedBrowser("网页接口被风控（%s）" % r.status_code)
    try:
        data = r.json()
    except Exception:
        raise NeedBrowser("网页接口返回异常（%s）" % r.status_code)

    code = data.get("code")
    if code in (-352, -412, -799, -403, -101):
        raise NeedBrowser("网页接口触发风控（%s）" % code)
    if code != 0:
        raise FetchError("B站返回错误：%s %s" % (code, data.get("message")))

    vlist = (data.get("data") or {}).get("list", {}).get("vlist", []) or []
    items = []
    for v in vlist:
        bvid = v.get("bvid") or ""
        items.append(
            {
                "id": bvid or str(v.get("aid")),
                "title": v.get("title", ""),
                "url": "https://www.bilibili.com/video/%s" % bvid,
                "ts": int(v.get("created") or time.time()),
            }
        )
    return items


def fetch_bilibili_profile(uid):
    """昵称 + 头像（失败不影响主流程）"""
    try:
        d = requests.get(
            "https://app.bilibili.com/x/v2/space?" + _app_sign(_app_params(uid)),
            headers=APP_HEADERS,
            timeout=10,
        ).json()
        if d.get("code") == 0:
            card = (d.get("data") or {}).get("card") or {}
            if card.get("name"):
                return {"name": card.get("name", ""), "avatar": card.get("face", "")}
    except Exception:
        pass

    s, _ = _bili_get_session()
    try:
        d = s.get(
            "https://api.bilibili.com/x/web-interface/card",
            params={"mid": uid},
            timeout=10,
        ).json()
        if d.get("code") == 0:
            card = (d.get("data") or {}).get("card") or {}
            return {"name": card.get("name", ""), "avatar": card.get("face", "")}
    except Exception:
        pass
    return {}


# ------------------------------------------------------------ 浏览器（真实 Chrome）
_BROWSER_LOCK = threading.RLock()
_session_lock = threading.RLock()
_browser = {"pw": None, "ctx": None, "page": None, "tid": None}
# 优先用本机已安装的 Chrome / Edge：比 Playwright 自带内核更不容易被平台风控识别
CHANNELS = ("chrome", "msedge", None)


def _page_alive(page):
    try:
        return page is not None and not page.is_closed()
    except Exception:
        return False


def _close_browser_locked():
    global _browser
    try:
        if _browser.get("ctx"):
            _browser["ctx"].close()
    except Exception:
        pass
    try:
        if _browser.get("pw"):
            _browser["pw"].stop()
    except Exception:
        pass
    _browser = {"pw": None, "ctx": None, "page": None, "tid": None}


def browser_page(profile_dir, headless=True):
    """获取一个可复用的页面：同一线程共用一个浏览器实例

    注意 Playwright 的 sync 对象只能在创建它的线程里用，
    所以每次抓取都从 browser_session() 进出，退出时在本线程关掉浏览器。
    """
    with _BROWSER_LOCK:
        tid = threading.get_ident()
        if _browser.get("tid") == tid and _page_alive(_browser.get("page")):
            return _browser["page"]

        if _browser.get("page") is not None:
            if _browser.get("tid") == tid:
                _close_browser_locked()
            else:
                # 别的线程还拿着浏览器，这里不能碰（Playwright 会报跨线程错误）
                raise FetchError("抓取器正被另一个线程占用，稍后重试")

        os.makedirs(profile_dir, exist_ok=True)
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise FetchError(
                "未安装 playwright。请双击「启动_Windows.bat」，它会自动装好依赖"
            )

        pw = sync_playwright().start()
        last_err = None
        for channel in CHANNELS:
            try:
                kwargs = dict(
                    user_data_dir=profile_dir,
                    headless=headless,
                    viewport={"width": 1440, "height": 900},
                    locale="zh-CN",
                    args=["--disable-blink-features=AutomationControlled"],
                )
                if channel:
                    kwargs["channel"] = channel
                ctx = pw.chromium.launch_persistent_context(**kwargs)
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                page.set_default_timeout(45000)
                try:
                    # 抹掉 navigator.webdriver，抖音对这种指纹比较敏感
                    ctx.add_init_script(
                        "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});"
                    )
                except Exception:
                    pass
                _browser.update(pw=pw, ctx=ctx, page=page, tid=threading.get_ident())
                return page
            except Exception as e:
                last_err = e
                try:
                    time.sleep(1)
                except Exception:
                    pass
                continue

        try:
            pw.stop()
        except Exception:
            pass
        raise FetchError(
            "浏览器启动失败：%s\n可以先关掉任务管理器里残留的 chrome.exe 再试" % str(last_err)[:200]
        )


def close_browser():
    """关掉本进程持有的浏览器（扫码登录、切换账号前要先关）"""
    with _BROWSER_LOCK:
        _close_browser_locked()


@contextlib.contextmanager
def browser_session():
    """一次抓取用一个浏览器，退出时在本线程关掉，避免 Playwright 的跨线程报错"""
    with _session_lock:
        try:
            yield
        finally:
            try:
                close_browser()
            except Exception:
                pass


_BILI_JS = """() => {
  const out = [], seen = new Set();
  document.querySelectorAll('.bili-video-card').forEach(card => {
    const a = card.querySelector('a[href*="/video/BV"]');
    if (!a) return;
    const m = (a.getAttribute('href') || '').match(/(BV[0-9A-Za-z]{10,})/);
    if (!m || seen.has(m[1])) return;
    seen.add(m[1]);
    const t = card.querySelector('.bili-video-card__title, [class*="__title"]');
    let title = t ? (t.getAttribute('title') || t.innerText || '') : '';
    if (!title) {
      const img = a.querySelector('img');
      title = (img && (img.getAttribute('alt') || '')) || '';
    }
    title = (title || '').replace(/\\s+/g, ' ').trim();
    out.push({id: m[1], title: title.slice(0, 120)});
  });
  return out;
}"""


def scrape_bilibili_videos(uid, profile_dir, limit=15, tries=4):
    """兜底：用真实浏览器打开 B站投稿页，直接从 DOM 里取最新投稿"""
    url = "https://space.bilibili.com/%s/video" % uid
    last_msg = ""

    for i in range(tries):
        try:
            page = browser_page(profile_dir, headless=True)
            page.goto(url, timeout=45000, wait_until="domcontentloaded")
            try:
                page.wait_for_selector(".bili-video-card", timeout=15000)
            except Exception:
                pass
            page.wait_for_timeout(800)
            raw = page.evaluate(_BILI_JS) or []
        except Exception as e:
            msg = str(e)
            if "closed" in msg.lower() or "crash" in msg.lower() or "target" in msg.lower():
                close_browser()  # 浏览器被关掉/崩了，下一轮重建
                last_msg = "浏览器被关闭，已重启重试"
            else:
                last_msg = "投稿页打开失败：%s" % msg[:120]
            time.sleep(1 + i)
            continue

        if raw:
            items = []
            for it in raw[:limit]:
                items.append(
                    {
                        "id": it["id"],
                        "title": it.get("title") or "",
                        "url": "https://www.bilibili.com/video/%s" % it["id"],
                        "ts": int(time.time()),
                    }
                )
            return items

        last_msg = "页面里没出现投稿列表（被风控或页面改版）"
        page.wait_for_timeout(1000 + i * 1200)

    raise FetchError(
        "B站这次没给数据（%s）。多半是短时间访问太频繁被临时限流，不是配置问题，过几分钟会自动恢复"
        % last_msg
    )


_DOUYIN_JS = """() => {
  const out = [], seen = new Set();
  document.querySelectorAll('a[href*="/video/"], a[href*="/note/"]').forEach(a => {
    const m = (a.getAttribute('href') || '').match(/\\/(video|note)\\/(\\d+)/);
    if (!m || seen.has(m[2])) return;
    seen.add(m[2]);
    const li = a.closest('li, [data-e2e="user-post-item"]');
    const img = a.querySelector('img');
    let title = (a.getAttribute('aria-label') || (img && img.getAttribute('alt')) || '').trim();
    if (!title && li) {
      const d = li.querySelector('[data-e2e="video-desc"], [data-e2e="user-post-item-desc"]');
      if (d) title = (d.innerText || '').trim();
      if (!title) title = (li.innerText || '').split('\\n')[0].trim();
    }
    title = (title || '').replace(/\\s+/g, ' ').trim();
    out.push({id: m[2], title: title.slice(0, 120), href: a.getAttribute('href')});
  });
  return out;
}"""


def _douyin_need_login(page):
    """判断抖音页面是不是被弹回首页（未登录）"""
    try:
        if "/user/" not in (page.url or ""):
            return True
        if page.query_selector("#login-panel-new") is not None:
            return True
        if page.query_selector(".login-mask, [data-e2e='login-guide']") is not None:
            return True
    except Exception:
        pass
    return False


def fetch_douyin(sec_uid, profile_dir, limit=15):
    """抖音：先截它自己的接口返回（最准），接口没截到再解析页面 DOM"""
    url = "https://www.douyin.com/user/%s" % sec_uid
    last_msg = ""

    for i in range(2):
        posts = []

        def _on_resp(resp):
            try:
                u = resp.url or ""
                if "/aweme/post/" not in u:
                    return
                if "json" not in (resp.headers.get("content-type") or ""):
                    return
                data = resp.json()
                lst = data.get("aweme_list") or []
                if lst:
                    posts.extend(lst)
            except Exception:
                pass

        raw = []
        try:
            page = browser_page(profile_dir, headless=True)
            try:
                page.on("response", _on_resp)
            except Exception:
                pass
            page.goto(url, timeout=45000, wait_until="domcontentloaded")
            page.wait_for_timeout(2600 + i * 1500)
            for _ in range(3):
                try:
                    page.mouse.wheel(0, 700)
                    page.wait_for_timeout(800)
                except Exception:
                    break
            page.wait_for_timeout(1200)
            try:
                page.remove_listener("response", _on_resp)
            except Exception:
                pass
            if not posts and _douyin_need_login(page):
                raise FetchError("抖音需要登录：点「登录 B站 / 抖音 / 小红书」，在弹窗里扫码一次就好")
            raw = page.evaluate(_DOUYIN_JS) or []
        except FetchError:
            raise
        except Exception as e:
            msg = str(e)
            if "closed" in msg.lower() or "crash" in msg.lower() or "target" in msg.lower():
                close_browser()
                last_msg = "浏览器被关闭，已重启重试"
            else:
                last_msg = "主页打开失败：%s" % msg[:120]
            time.sleep(1 + i)
            continue

        items = []
        seen = set()
        for a in posts:
            aid = str(a.get("aweme_id") or "")
            if not aid or aid in seen:
                continue
            seen.add(aid)
            desc = (a.get("desc") or "").strip() or "（无标题）"
            ctime = a.get("create_time")
            items.append(
                {
                    "id": aid,
                    "title": desc[:120],
                    "url": "https://www.douyin.com/video/%s" % aid,
                    "ts": int(ctime) if ctime else int(time.time()),
                }
            )
            if len(items) >= limit:
                break

        if items:
            return items

        if raw:
            items = []
            for it in raw[:limit]:
                href = it.get("href") or ""
                link = href if href.startswith("http") else "https://www.douyin.com" + href
                items.append(
                    {
                        "id": it["id"],
                        "title": it.get("title") or "",
                        "url": link.split("?")[0],
                        "ts": int(time.time()),
                    }
                )
            return items

        last_msg = "主页里没出现作品，可能登录态失效"

    raise FetchError("抖音抓不到作品：%s。先确认登录还在，再点「检查」重试" % last_msg)


def fetch_douyin_profile(sec_uid, profile_dir=None):
    """抖音昵称：先走移动端用户信息接口（不用登录、秒回），失败再用浏览器兜底"""
    try:
        r = requests.get(
            "https://www.iesdouyin.com/web/api/v2/user/info/",
            params={"sec_uid": sec_uid},
            headers={"User-Agent": UA_MOBILE},
            timeout=12,
        )
        if r.status_code == 200:
            info = (r.json() or {}).get("user_info") or {}
            if info.get("nickname"):
                return {
                    "name": (info.get("nickname") or "").strip(),
                    "avatar": ((info.get("avatar_larger") or {}).get("url_list") or [""])[0],
                }
    except Exception:
        pass

    if not profile_dir:
        return {}
    try:
        page = browser_page(profile_dir, headless=True)
        page.goto("https://www.douyin.com/user/%s" % sec_uid, timeout=45000, wait_until="domcontentloaded")
        page.wait_for_timeout(1800)
        name = page.evaluate(
            """() => {
                const h = document.querySelector('[data-e2e="user-title"] h1, h1, [data-e2e="user-title"]');
                return h ? (h.innerText || '').trim() : '';
            }"""
        )
        if name:
            return {"name": name}
    except Exception:
        pass
    return {}


def parse_douyin_secuid(text):
    text = (text or "").strip()
    m = re.search(r"douyin\.com/user/([A-Za-z0-9_\-]+)", text)
    if m:
        return m.group(1)
    if re.match(r"^MS4wLjABAAAA[A-Za-z0-9_\-]+$", text):
        return text
    m = re.search(r"(v\.douyin\.com/[A-Za-z0-9]+)", text)
    if m:
        return "SHORT:" + m.group(1)
    return None


def resolve_douyin_short(short_url):
    try:
        r = requests.get(
            "https://" + short_url, headers={"User-Agent": UA_DESKTOP}, timeout=12, allow_redirects=True
        )
        m = re.search(r"douyin\.com/user/([A-Za-z0-9_\-]+)", r.url)
        if m:
            return m.group(1)
    except Exception as e:
        raise FetchError("短链解析失败：%s" % e)
    raise FetchError("这个短链没解析出用户主页：请在抖音 App 里打开博主主页 → 分享 → 复制链接")


# -------------------------------------------------------------------- 小红书
_XHS_JS = """() => {
  const out = [], seen = new Set();
  document.querySelectorAll('a[href*="/explore/"]').forEach(a => {
    const m = (a.getAttribute('href') || '').match(/\\/explore\\/([0-9a-zA-Z]{20,32})/);
    if (!m || seen.has(m[1])) return;
    seen.add(m[1]);
    const card = a.closest('section, li, [class*=note-item]') || a.parentElement;
    let title = (a.getAttribute('aria-label') || '').trim();
    if (!title && card) {
      const t = card.querySelector('[class*=title] span, .footer .title, .note-title');
      if (t) title = (t.innerText || '').trim();
      if (!title) title = (card.innerText || '').split('\\n')[0].trim();
    }
    title = (title || '').replace(/\\s+/g, ' ').trim();
    out.push({id: m[1], title: title.slice(0, 120), href: a.getAttribute('href')});
  });
  return out;
}"""


def parse_xhs_user(text):
    text = (text or "").strip()
    m = re.search(r"xiaohongshu\.com/user/profile/([0-9a-zA-Z]{16,32})", text)
    if m:
        return m.group(1)
    if re.match(r"^[0-9a-f]{24}$", text):
        return text
    m = re.search(r"(xhslink\.com/[A-Za-z0-9]+)", text)
    if m:
        return "SHORT:" + m.group(1)
    return None


def resolve_xhs_short(short_url):
    try:
        r = requests.get(
            "https://" + short_url, headers={"User-Agent": UA_MOBILE}, timeout=15, allow_redirects=True
        )
        m = re.search(r"user/profile/([0-9a-zA-Z]{16,32})", r.url) or re.search(
            r"user/profile/([0-9a-zA-Z]{16,32})", r.text
        )
        if m:
            return m.group(1)
    except Exception as e:
        raise FetchError("短链解析失败：%s" % e)
    raise FetchError("这个短链没解析出主页：在小红书 App 里打开博主主页 → 右上角分享 → 复制链接")


def fetch_xhs(user_id, profile_dir, limit=20):
    """小红书博主笔记：开浏览器读页面 + 截它的 user_posted 接口（需先登录一次）"""
    url = "https://www.xiaohongshu.com/user/profile/%s" % user_id
    last_msg = ""

    for i in range(2):
        notes = []

        def _on_resp(resp):
            try:
                u = resp.url or ""
                if "user_posted" not in u and "user/note" not in u:
                    return
                if "json" not in (resp.headers.get("content-type") or ""):
                    return
                data = (resp.json() or {}).get("data") or {}
                for n in data.get("notes") or []:
                    notes.append(n)
            except Exception:
                pass

        raw = []
        try:
            page = browser_page(profile_dir, headless=True)
            try:
                page.on("response", _on_resp)
            except Exception:
                pass
            page.goto(url, timeout=45000, wait_until="domcontentloaded")
            page.wait_for_timeout(3200 + i * 1500)
            for _ in range(2):
                try:
                    page.mouse.wheel(0, 800)
                    page.wait_for_timeout(900)
                except Exception:
                    break
            try:
                page.remove_listener("response", _on_resp)
            except Exception:
                pass
            if not notes:
                title = page.title() or ""
                if "安全限制" in title or "/user/profile/" not in (page.url or ""):
                    raise FetchError("小红书需要登录：点「登录 B站 / 抖音 / 小红书」，扫码一次就好")
            raw = page.evaluate(_XHS_JS) or []
        except FetchError:
            raise
        except Exception as e:
            msg = str(e)
            if "closed" in msg.lower() or "crash" in msg.lower() or "target" in msg.lower():
                close_browser()
                last_msg = "浏览器被关闭，已重启重试"
            else:
                last_msg = "主页打开失败：%s" % msg[:120]
            time.sleep(1 + i)
            continue

        items = []
        seen = set()
        for n in notes:
            card = n.get("note_card") or {}
            nid = str(n.get("note_id") or card.get("note_id") or "")
            if not nid or nid in seen:
                continue
            seen.add(nid)
            title = (card.get("display_title") or card.get("title") or "").strip() or "（无标题）"
            ts = 0
            for k in ("time", "last_update_time", "publish_time"):
                v = n.get(k) if n.get(k) else card.get(k)
                if isinstance(v, (int, float)) and v > 0:
                    ts = int(v)
                    break
            if ts > 10 ** 12:
                ts = ts // 1000
            items.append(
                {
                    "id": nid,
                    "title": title[:120],
                    "url": "https://www.xiaohongshu.com/explore/%s" % nid,
                    "ts": ts or int(time.time()),
                }
            )
            if len(items) >= limit:
                break
        if items:
            return items

        if raw:
            items = []
            for it in raw[:limit]:
                href = it.get("href") or ""
                link = href if href.startswith("http") else "https://www.xiaohongshu.com" + href
                items.append(
                    {
                        "id": it["id"],
                        "title": it.get("title") or "（无标题）",
                        "url": link.split("?")[0],
                        "ts": int(time.time()),
                    }
                )
            return items

        last_msg = "主页里没出现笔记，可能登录态失效"

    raise FetchError("小红书抓不到笔记：%s。先确认登录还在，再点「检查」重试" % last_msg)


def fetch_xhs_profile(user_id, profile_dir):
    try:
        page = browser_page(profile_dir, headless=True)
        page.goto("https://www.xiaohongshu.com/user/profile/%s" % user_id, timeout=45000, wait_until="domcontentloaded")
        page.wait_for_timeout(2600)
        name = page.evaluate(
            """() => {
                const n = document.querySelector('.user-name, [class*=user-name], .info .name');
                return n ? (n.innerText || '').trim() : '';
            }"""
        )
        if name:
            return {"name": name}
        title = page.title() or ""
        if " - 小红书" in title:
            return {"name": title.split(" - 小红书")[0].strip()}
    except Exception:
        pass
    return {}


# -------------------------------------------------------------------- Mock
def fetch_mock(key):
    """示例源：每次随机产生一条新“作品”，用来验证推送通道是否通畅"""
    n = random.randint(1, 9999)
    return [
        {
            "id": "mock-%d-%d" % (int(time.time()) // 60, n),
            "title": "测试作品 #%d（这条只是示例，用来验证通知能不能收到）" % n,
            "url": "https://example.com/mock/%d" % n,
            "ts": int(time.time()),
        }
    ]
