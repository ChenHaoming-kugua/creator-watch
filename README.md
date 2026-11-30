# CreatorWatch · 博主更新提醒

> 只盯你自己选的博主：B站、抖音、小红书更新了，就推到你手机上。纯本地运行，数据只存在自己电脑里。

![Python](https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.x-000000?logo=flask&logoColor=white)
![Playwright](https://img.shields.io/badge/Playwright-Chromium-2EAD33?logo=playwright&logoColor=white)

## 能做什么

- 订阅 B站 UP 主、抖音博主、小红书博主，逐个开关、随时增删，只推你选中的
- 后台按间隔自动检查（默认 10 分钟，可调，带随机抖动）
- 发现新投稿 / 新视频 / 新笔记就推送：标题 + 直链，点开就能看
- 首次订阅只建立基线，不会把历史作品一次性刷给你
- 通知通道任选：PushPlus / WxPusher / 企业微信应用 / Bark / Server酱 / 飞书 / 企业微信机器人 / Telegram
- 网页界面，同一 WiFi 下手机也能打开（把地址里的 `127.0.0.1` 换成电脑内网 IP）

```mermaid
flowchart LR
    A[定时器 / 手动检查] --> B[抓取 B站 / 抖音 / 小红书]
    B --> C[对比本地 data.db]
    C -->|发现新内容| D[推送通道]
    C -->|没有新内容| E[写日志]
    D --> F[微信 / 手机 / 群机器人]
```

## 快速开始

### Windows（一键）

1. 安装 Python 3.9+（3.12 / 3.13 都行），安装时勾选 **Add python.exe to PATH**。
2. 双击 `启动_Windows.bat`。
3. 第一次启动会自动创建 `.venv`、安装依赖（约 1～2 分钟），然后打开 `http://127.0.0.1:5151`。

启动器会优先找本机真实的 Python，不会用 Windows 商店的占位 Python，也不会污染系统环境。它使用本机已装的 Chrome / Edge 内核，不需要额外下载浏览器。

### macOS / Linux

```bash
bash start.sh
```

> 这个终端窗口别关，关掉就等于退出。要停止按 `Ctrl+C`。

## 添加博主

| 平台 | 怎么加 | 是否需要登录 |
|---|---|---|
| B站 | 填 `space.bilibili.com/123456`，或直接填 UID | 不需要 |
| 抖音 | 先点「登录 B站 / 抖音 / 小红书」扫码，再粘 `douyin.com/user/MS4wLjAB...` 主页链接 | 需要扫码一次 |
| 小红书 | 先扫码登录，再粘 `xiaohongshu.com/user/profile/...` 主页链接 | 需要扫码一次 |
| 示例源 | 添加一个「示例源」，每次检查都会造一条假更新 | 不需要 |

抖音分享出来的 `v.douyin.com/xxx` 短链、小红书 `xhslink.com/xxx` 短链也能直接粘，工具会自动解析。

## 配置通知

填完点「保存」，再点「发一条测试」，手机收到就说明通了。微信通道建议只开一个，开多个会重复提醒。

| 通道 | 怎么拿地址 |
|---|---|
| PushPlus（个人微信，最省事） | pushplus.plus 微信扫码登录 →「一对一发送」复制 token |
| WxPusher（个人微信，可多人） | wxpusher.zjiecode.com 建应用拿 appToken → 扫码关注拿 UID |
| 企业微信应用 | 后台建自建应用，拿 corpId + Secret + AgentId；开「微信插件」后微信里也能收 |
| Bark（iPhone） | App Store 装 Bark，复制 `https://api.day.app/xxxx` |
| Server酱 | sct.ftqq.com 微信扫码，复制 SendKey |
| 飞书 / 企业微信群机器人 | 群设置 → 群机器人 → 添加 → 复制 webhook |
| Telegram | @BotFather 建 bot 拿 token，再拿自己的 chat_id |
| 微信 ClawBot | 需要本机已装 OpenClaw 并登录对应微信 bot；没有的话用上面的通道 |

## 数据与隐私

所有数据都在项目目录，不上传云端：

| 文件 | 内容 | 是否提交到 Git |
|---|---|---|
| `config.json` | 订阅列表、通知通道配置 | 否（已加入 `.gitignore`） |
| `data.db` | 已推送记录，用于防重复提醒 | 否 |
| `browser_profile/` | B站/抖音/小红书登录态（Cookie） | 否 |
| `.venv/` | 本地 Python 虚拟环境 | 否 |

首次运行如果没有 `config.json`，程序会自动生成默认配置；也可以复制 `config.example.json` 为 `config.json` 再改。

## 项目结构

```text
creator-watch/
├─ app.py                Flask 入口、页面与 API
├─ fetchers.py           B站 / 抖音 / 小红书抓取
├─ notify.py             多通道推送
├─ store.py              config.json + SQLite 存储
├─ login_douyin.py       抖音/小红书扫码登录
├─ launcher.ps1          Windows 启动器（找 Python、建 venv、装依赖）
├─ 启动_Windows.bat      Windows 双击入口
├─ start.sh              macOS / Linux 启动脚本
├─ templates/index.html  网页界面
├─ requirements.txt      Flask / Requests / Playwright
└─ config.example.json   无隐私的示例配置
```

## 常见问题

**B站这次没给数据？**  
B站平时走客户端接口，只有接口偶发抽风时才用浏览器兜底，并在 3 分钟后重试一次。别连着猛点「检查」。

**抖音 / 小红书抓不到作品？**  
九成是登录态失效。点「登录 B站 / 抖音 / 小红书」重新扫码一次。抖音对访问频率敏感，间隔建议 ≥10 分钟。

**双击后闪一下就没了？**  
先看终端里的报错。如果是「没找到可用的 Python」，去 python.org 装 3.12/3.13，安装时勾选 Add python.exe to PATH。

**端口被占用？**  
可能已经开着一个了：再双击会自动打开已有页面。确实被别的软件占用时，命令行跑 `python app.py --port 5152`。

**关掉电脑还提醒吗？**  
不会。这是本地工具，关机/休眠就停。想 7×24 跑，放常开的小主机或云服务器上。

## 合规提醒

仅供个人自用：只读取公开页面信息、低频访问、不绕过付费/权限内容、不批量抓取和二次分发。请遵守 B站、抖音、小红书的用户协议；若平台规则不允许，请停止使用。
