# -*- coding: utf-8 -*-
"""配置与本地数据存储"""
import copy
import json
import os
import sqlite3
import threading
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
DB_PATH = os.path.join(BASE_DIR, "data.db")

_lock = threading.RLock()

DEFAULT_CONFIG = {
    "interval_minutes": 10,
    "jitter": True,
    "notify": {
        "bark": "",            # 例：https://api.day.app/你的key
        "serverchan": "",      # 例：SCT开头的SendKey
        "feishu": "",          # 飞书群自定义机器人 webhook
        "wecom": "",           # 企业微信群机器人 webhook
        "telegram_token": "",
        "telegram_chat": "",
        "pushplus": "",
        "wxpusher_app": "",
        "wxpusher_uid": "",
        "wxpusher_topic": "",
        "wecom_corpid": "",
        "wecom_secret": "",
        "wecom_agentid": "",
        "wecom_touser": "",
        "clawbot_on": False,
        "clawbot_account": "",
    },
    "subs": [],
}


def load_config():
    with _lock:
        if not os.path.exists(CONFIG_PATH):
            save_config(DEFAULT_CONFIG)
            return copy.deepcopy(DEFAULT_CONFIG)
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        for k, v in DEFAULT_CONFIG.items():
            if k not in cfg:
                cfg[k] = copy.deepcopy(v)
        for k, v in DEFAULT_CONFIG["notify"].items():
            cfg["notify"].setdefault(k, v)
        return cfg


def save_config(cfg):
    with _lock:
        tmp = CONFIG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, CONFIG_PATH)


def update_subs(subs):
    """把检查过程中产生的字段（上次检查时间、基线、错误）合并回配置，
    但不动别人刚加的订阅，避免整份配置覆盖把新订阅冲掉"""
    with _lock:
        cfg = load_config()
        by_id = {s["id"]: s for s in cfg["subs"]}
        for s in subs:
            cur = by_id.get(s["id"])
            if cur is None:
                continue
            for k in ("name", "enabled", "last_check", "last_new", "last_new_title", "error", "baseline", "count"):
                if k in s:
                    cur[k] = s[k]
        save_config(cfg)


def get_db():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS items("
        "sub_id TEXT, item_id TEXT, title TEXT, url TEXT, ts INTEGER, "
        "pushed INTEGER DEFAULT 0, PRIMARY KEY(sub_id,item_id))"
    )
    conn.execute("CREATE TABLE IF NOT EXISTS logs(ts INTEGER, level TEXT, msg TEXT)")
    return conn


_db_conn = None


def db():
    global _db_conn
    with _lock:
        if _db_conn is None:
            _db_conn = get_db()
        return _db_conn


def add_log(msg, level="info"):
    conn = db()
    with _lock:
        conn.execute("INSERT INTO logs VALUES(?,?,?)", (int(time.time()), level, str(msg)[:2000]))
        conn.execute("DELETE FROM logs WHERE ts < ?", (int(time.time()) - 7 * 86400,))
        conn.commit()


def get_logs(limit=200):
    conn = db()
    with _lock:
        rows = conn.execute(
            "SELECT ts, level, msg FROM logs ORDER BY ts DESC LIMIT ?", (limit,)
        ).fetchall()
    return [{"ts": r[0], "level": r[1], "msg": r[2]} for r in rows]


def known_ids(sub_id):
    conn = db()
    with _lock:
        rows = conn.execute("SELECT item_id FROM items WHERE sub_id=?", (sub_id,)).fetchall()
    return {r[0] for r in rows}


def save_items(sub_id, items, pushed=False):
    conn = db()
    with _lock:
        for it in items:
            conn.execute(
                "INSERT OR IGNORE INTO items VALUES(?,?,?,?,?,?)",
                (sub_id, it["id"], it.get("title", ""), it.get("url", ""), int(it.get("ts") or time.time()), 1 if pushed else 0),
            )
        conn.commit()


def latest_items(sub_id, limit=30):
    conn = db()
    with _lock:
        rows = conn.execute(
            "SELECT item_id,title,url,ts FROM items WHERE sub_id=? ORDER BY ts DESC LIMIT ?",
            (sub_id, limit),
        ).fetchall()
    return [{"id": r[0], "title": r[1], "url": r[2], "ts": r[3]} for r in rows]
