# -*- coding: utf-8 -*-
"""推送通道：微信 ClawBot / Bark / Server酱 / 飞书机器人 / 企业微信 / Telegram"""
import base64
import json
import os
import urllib.parse

import requests

HEADERS = {"User-Agent": "CreatorWatch/1.0"}


def _post(url, json_body=None, data=None, timeout=10):
    r = requests.post(url, json=json_body, data=data, headers=HEADERS, timeout=timeout)
    r.raise_for_status()
    try:
        return r.json()
    except Exception:
        return r.text


def send_bark(base, title, body, link=""):
    base = base.rstrip("/")
    url = "%s/%s/%s" % (base, urllib.parse.quote(title, safe=""), urllib.parse.quote(body, safe=""))
    if link:
        url += "?url=" + urllib.parse.quote(link, safe="")
    return _post(url)


def send_serverchan(key, title, body):
    return _post(
        "https://sctapi.ftqq.com/%s.send" % key,
        data={"title": title, "desp": body},
    )


def send_feishu(webhook, text):
    return _post(webhook, json_body={"msg_type": "text", "content": {"text": text}})


def send_wecom(webhook, text):
    return _post(webhook, json_body={"msgtype": "text", "text": {"content": text}})


def send_telegram(token, chat_id, text):
    return _post(
        "https://api.telegram.org/bot%s/sendMessage" % token,
        json_body={"chat_id": chat_id, "text": text, "disable_web_page_preview": False},
    )


# --------------------------------------------------------------- 微信通道
def send_pushplus(token, title, content, link=""):
    """PushPlus：微信公众号推送，个人微信直接收到"""
    body = content + ('\n\n<a href="%s">点此打开</a>' % link if link else "")
    r = _post(
        "https://www.pushplus.plus/send",
        json_body={"token": token, "title": title, "content": body, "template": "html"},
    )
    if isinstance(r, dict) and r.get("code") not in (200, None):
        raise RuntimeError("PushPlus 返回：%s" % (r.get("msg") or r))
    return r


def send_wxpusher(app_token, uids=None, topic_ids=None, summary="", content=""):
    """WxPusher：扫码关注后，微信服务号里收到"""
    body = {"appToken": app_token, "content": content, "summary": summary, "contentType": 1}
    if uids:
        body["uids"] = uids
    if topic_ids:
        body["topicIds"] = topic_ids
    r = _post("https://wxpusher.zjiecode.com/api/send/message", json_body=body)
    if isinstance(r, dict) and r.get("code") != 1000:
        raise RuntimeError("WxPusher 返回：%s" % (r.get("msg") or r))
    return r


_wx_token_cache = {"token": "", "expire": 0}


def _clawbot_state_dir():
    home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    return os.path.join(home, ".openclaw", "openclaw-weixin")


def clawbot_accounts():
    """列出本机 OpenClaw 里已绑定的微信 bot 账号"""
    d = _clawbot_state_dir()
    try:
        with open(os.path.join(d, "accounts.json"), "r", encoding="utf-8") as f:
            return [str(x) for x in (json.load(f) or []) if x]
    except Exception:
        return []


def send_clawbot(text, account=""):
    """走本机 OpenClaw 的微信渠道（iLink bot）直接发消息

    微信后端要求带上“收件人入站消息”下发的 context token，
    所以前提是：你给这个 bot 发过至少一句话。
    """
    import random

    import requests

    d = _clawbot_state_dir()
    accs = clawbot_accounts()
    if not accs:
        raise RuntimeError("还没有绑定微信 bot（OpenClaw 里没有 openclaw-weixin 账号）")
    account = (account or "").strip() or accs[0]

    with open(os.path.join(d, "accounts", account + ".json"), "r", encoding="utf-8") as f:
        acc = json.load(f)
    with open(os.path.join(d, "accounts", account + ".context-tokens.json"), "r", encoding="utf-8") as f:
        tokens = json.load(f)

    to = acc.get("userId", "")
    ctx = ""
    for k, v in tokens.items():
        if k.lower() == to.lower():
            ctx = v
    if not ctx:
        raise RuntimeError("缺 context token：先在微信里给这个 bot 发一句话，再点测试")

    uin = base64.b64encode(str(random.randint(1, 4294967295)).encode()).decode()
    headers = {
        "Content-Type": "application/json",
        "AuthorizationType": "ilink_bot_token",
        "X-WECHAT-UIN": uin,
        "iLink-App-Id": "bot",
        "iLink-App-ClientVersion": str((3 << 16) | (3 << 8) | 2),
        "Authorization": "Bearer " + acc.get("token", ""),
    }
    body = {
        "msg": {
            "from_user_id": "",
            "to_user_id": to,
            "client_id": "openclaw-weixin-%d" % random.randint(10 ** 11, 10 ** 12),
            "message_type": 2,
            "message_state": 2,
            "item_list": [{"type": 1, "text_item": {"text": text}}],
            "context_token": ctx,
        },
        "base_info": {"channel_version": "3.3.2", "bot_agent": "CreatorWatch"},
    }
    url = acc.get("baseUrl", "").rstrip("/") + "/ilink/bot/sendmessage"
    r = requests.post(url, headers=headers, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), timeout=20)
    if r.status_code != 200:
        raise RuntimeError("微信推送 HTTP %s：%s" % (r.status_code, r.text[:160]))
    try:
        data = r.json()
    except Exception:
        data = {}
    if data.get("ret") not in (0, None):
        raise RuntimeError("微信推送失败：%s" % (data.get("errmsg") or data))
    return data


def send_wecom_app(corpid, secret, agentid, touser, text):
    """企业微信应用消息：开启微信插件后，在微信里就能收"""
    import time

    if _wx_token_cache["expire"] < time.time() + 60:
        r = _post(
            "https://qyapi.weixin.qq.com/cgi-bin/gettoken?corpid=%s&corpsecret=%s" % (corpid, secret)
        )
        if isinstance(r, dict) and r.get("errcode") not in (0, None):
            raise RuntimeError("企业微信获取 token 失败：%s %s" % (r.get("errcode"), r.get("errmsg")))
        _wx_token_cache["token"] = r.get("access_token", "")
        _wx_token_cache["expire"] = time.time() + int(r.get("expires_in", 7200))
    token = _wx_token_cache["token"]
    r = _post(
        "https://qyapi.weixin.qq.com/cgi-bin/message/send?access_token=%s" % token,
        json_body={
            "touser": touser or "@all",
            "msgtype": "text",
            "agentid": int(agentid),
            "text": {"content": text},
        },
    )
    if isinstance(r, dict) and r.get("errcode") not in (0, None):
        raise RuntimeError("企业微信发送失败：%s %s" % (r.get("errcode"), r.get("errmsg")))
    return r



def notify_all(cfg, title, body, link="", logger=None):
    """按配置把所有启用的通道推一遍，返回成功的通道名"""
    n = cfg.get("notify", {})
    ok, errs = [], []

    def run(name, fn):
        try:
            fn()
            ok.append(name)
        except Exception as e:
            errs.append("%s: %s" % (name, e))

    if n.get("bark"):
        run("Bark", lambda: send_bark(n["bark"], title, body, link))
    if n.get("serverchan"):
        run("Server酱", lambda: send_serverchan(n["serverchan"], title, body + ("\n\n" + link if link else "")))
    if n.get("feishu"):
        run("飞书", lambda: send_feishu(n["feishu"], "%s\n%s\n%s" % (title, body, link)))
    if n.get("wecom"):
        run("企业微信", lambda: send_wecom(n["wecom"], "%s\n%s\n%s" % (title, body, link)))
    if n.get("telegram_token") and n.get("telegram_chat"):
        run("Telegram", lambda: send_telegram(n["telegram_token"], n["telegram_chat"], "%s\n%s\n%s" % (title, body, link)))

    # 微信
    if n.get("clawbot_on"):
        run(
            "微信·ClawBot",
            lambda: send_clawbot(
                "%s\n%s%s" % (title, body, ("\n" + link) if link else ""),
                n.get("clawbot_account") or "",
            ),
        )
    if n.get("pushplus"):
        run("微信·PushPlus", lambda: send_pushplus(n["pushplus"], title, body, link))
    if n.get("wxpusher_app") and (n.get("wxpusher_uid") or n.get("wxpusher_topic")):
        uids = [u.strip() for u in (n.get("wxpusher_uid") or "").split(",") if u.strip()]
        topics = [int(t) for t in (n.get("wxpusher_topic") or "").replace("，", ",").split(",") if t.strip().isdigit()]

        def _wp():
            return send_wxpusher(
                n["wxpusher_app"], uids=uids or None, topic_ids=topics or None,
                summary=title, content="%s\n%s" % (body, link),
            )

        run("微信·WxPusher", _wp)
    if n.get("wecom_corpid") and n.get("wecom_secret") and n.get("wecom_agentid"):
        run(
            "微信·企业微信应用",
            lambda: send_wecom_app(
                n["wecom_corpid"], n["wecom_secret"], n["wecom_agentid"],
                n.get("wecom_touser") or "@all", "%s\n%s\n%s" % (title, body, link),
            ),
        )

    if logger:
        if ok:
            logger("推送成功：%s" % "、".join(ok))
        if errs:
            logger("推送失败：" + "；".join(errs), "warn")
    return ok, errs
