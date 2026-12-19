# strata-telegram-bot

**用 Telegram 私聊，随时调用家里跑的 Strata 大模型。**

[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![CI](https://github.com/Niko1221/strata-telegram-bot/actions/workflows/ci.yml/badge.svg)](https://github.com/Niko1221/strata-telegram-bot/actions)
[![Multi-arch](https://github.com/Niko1221/strata-telegram-bot/actions/workflows/docker.yml/badge.svg)](https://github.com/Niko1221/strata-telegram-bot/actions)
[![Upstream: Niko1221/Strata](https://img.shields.io/badge/upstream-Niko1221%2FStrata-0ab887.svg)](https://github.com/Niko1221/Strata)

> 本项目是 [Niko1221/Strata](https://github.com/Niko1221/Strata) 的**生态补充项目（companion repo）**，不是 fork，也不是替代品。
> 推理引擎、模型打包（Compact / Balanced / Ultra）、Intel / AMD / NVIDIA / Apple 硬件适配、一键安装器，全部由主项目 Strata 提供。
> 这里只做一件事：**把本地 Strata 服务接到 Telegram**，让手机变成一个很薄的远程终端。

---

## 为什么有这个项目

Strata 让消费级硬件也能跑大模型：Windows / Linux / Mac 一键安装，显卡 6 GiB 起步，Mac 16 GiB 起步。但模型跑在书房那台机器上，人却常常在沙发、在通勤路上、在床上。

于是有了这个机器人：**Strata 负责推理，Telegram 负责把手机变成入口。**

- **不需要公网 IP、端口转发或 VPN**：只是你的机器出站访问 `api.telegram.org`，本地 Strata 继续只听 `127.0.0.1`
- **不需要再装一个客户端**：手机上的 Telegram 就是你的 UI，原生推送、跨平台、零学习成本
- **不需要把模型暴露到公网**：推理服务不出内网，机器人进程和 Strata 跑在同一台机器上

## 特性

- 🔁 **流式输出**：边生成边编辑同一条消息，首字延迟看得见
- 🧠 **多轮上下文**：按 chat 维护滚动历史，`/reset` 一键清空
- 🔒 **白名单**：`STRATA_ALLOWED_USERS` 只放行自己的 Telegram user id
- 🎛 **模型切换**：`/model` 列出本地已加载模型，`/model <name>` 按 chat 覆盖
- 🩺 **健康检查**：`/health` 直接探测本地 Strata 是否在线
- 🪶 **零重依赖**：只依赖 `python-telegram-bot` 与 `httpx`，核心代码两百行
- 🧩 **可复用**：`StrataClient` 是独立模块，可拿去做 CLI / Web / 其他 IM 适配
- 🐳 **可容器化**：纯 Python + 无状态，`docker run --network host` 即可跑

## 安装

前置条件：

1. 一台跑着 Strata 的机器（[下载最新版](https://github.com/Niko1221/Strata/releases/latest)），本地推理服务已启动
2. Python 3.10+
3. 一个从 [@BotFather](https://t.me/BotFather) 拿到的 bot token

```bash
git clone https://github.com/Niko1221/strata-telegram-bot.git
cd strata-telegram-bot
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e .
```

## 快速上手

```bash
export STRATA_TELEGRAM_TOKEN='123456:ABC-your-botfather-token'
export STRATA_API_BASE='http://127.0.0.1:8080/v1'
export STRATA_MODEL='local'
export STRATA_ALLOWED_USERS='123456789'   # 你的 Telegram user id，多人用逗号分隔

strata-telegram-bot
```

然后在 Telegram 里给 bot 发一句话，它就会转给本地 Strata 并流式回传。不知道自己 id 是多少？先给 bot 发 `/id`。

也可以把 `StrataClient` 当库用：

```python
import asyncio
from strata_telegram_bot.client import Message, StrataClient

async def main() -> None:
    async with StrataClient('http://127.0.0.1:8080/v1') as client:
        print(await client.list_models())
        print(await client.chat([Message('user', '用一句话解释模型量化')]))
        async for delta in client.stream_chat([Message('user', '写个快排')]):
            print(delta, end='', flush=True)

asyncio.run(main())
```

### 环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `STRATA_TELEGRAM_TOKEN` | 必填 | BotFather 给的 token |
| `STRATA_API_BASE` | `http://127.0.0.1:8080/v1` | 本地 Strata 的 OpenAI 风格接口地址 |
| `STRATA_MODEL` | `local` | 默认模型名，可被 `/model` 覆盖 |
| `STRATA_API_KEY` | 空 | 本地服务若开了鉴权就填 |
| `STRATA_ALLOWED_USERS` | 空（=所有人） | Telegram user id 白名单，强烈建议填 |
| `STRATA_SYSTEM_PROMPT` | 内置 | 系统提示词 |
| `STRATA_TEMPERATURE` | `0.7` | 采样温度 |
| `STRATA_MAX_TOKENS` | `1024` | 单次回复上限 |
| `STRATA_HISTORY_TURNS` | `12` | 保留对话轮数，`0` 表示无上下文 |
| `LOG_LEVEL` | `INFO` | 日志级别 |

### 兼容性说明

本项目只依赖两个 OpenAI 风格的本地接口：

- `GET  {STRATA_API_BASE}/models`
- `POST {STRATA_API_BASE}/chat/completions`（支持 SSE 流式）

如果你的 Strata 版本端口或路径不同，改 `STRATA_API_BASE` 即可；如果返回结构不同，只需要改 `src/strata_telegram_bot/client.py` 一个文件，其余代码不用动。

## 与主项目 Strata 的关系

- **定位**：这是生态补充，不是分叉。本文档不复制、不覆盖 Strata 的安装说明和模型列表，请以[主项目 README](https://github.com/Niko1221/Strata) 为准。
- **边界**：本项目**不做**推理、不做模型量化、不做硬件适配、不做安装器。所有算力相关的事情都在 Strata 里。
- **依赖方向**：`strata-telegram-bot` 依赖 Strata 的本地 HTTP 服务；Strata 不依赖本项目，也不会因为本项目改变任何行为。
- **贡献**：引擎/模型/硬件问题请去[主项目提 issue](https://github.com/Niko1221/Strata/issues)；机器人相关的问题留在这里。

## Roadmap

- [ ] 语音消息：Telegram voice → 转写 → 推理 → 可选 TTS 回传
- [ ] 图片输入：把截图/照片转成多模态消息发给本地模型
- [ ] 群组模式：@ 触发、会话隔离、每用户限流
- [ ] Webhook 部署模式（无公网 IP 时用反向隧道）
- [ ] `docker compose` 一键起 bot + 挂载宿主机 Strata
- [ ] `/stats`：展示本地吞吐（tok/s）、上下文占用
- [ ] 可选的 Markdown → Telegram 实体渲染

## License

MIT，见 [LICENSE](LICENSE)。与主项目 Strata 保持一致。

---

# strata-telegram-bot (English)

**Chat with the Strata model running on your own machine — from Telegram, on any phone.**

> This is a **companion repo** for [Niko1221/Strata](https://github.com/Niko1221/Strata). It is not a fork and not a replacement.
> The inference engine, model packs (Compact / Balanced / Ultra), Intel / AMD / NVIDIA / Apple support and the one-click installer all live in the main project.
> This repo does exactly one thing: **wire your local Strata server to Telegram** so your phone becomes a thin remote terminal.

## Why this exists

Strata makes big models run on consumer hardware: one-click install on Windows / Linux / Mac, starting at a 6 GiB GPU or a 16 GiB Mac. But the machine sits in your study while you sit on the couch.

So: **Strata does the inference, Telegram does the reach.**

- No public IP, no port forwarding, no VPN — your box only makes outbound calls to `api.telegram.org`
- No extra client app — native push, every platform, zero learning curve
- No exposed model — the local server keeps listening on `127.0.0.1` only

## Features

- 🔁 **Streaming**: one message edited live as tokens arrive
- 🧠 **Context**: rolling per-chat history, wipe with `/reset`
- 🔒 **Allowlist**: `STRATA_ALLOWED_USERS` keeps strangers out
- 🎛 **Model switch**: `/model` lists local models, `/model <name>` overrides per chat
- 🩺 **Health check**: `/health` pings the local Strata server
- 🪶 **Tiny**: `python-telegram-bot` + `httpx`, ~200 lines of core code
- 🧩 **Reusable**: `StrataClient` is standalone, use it for a CLI, a web app or another IM bridge

## Install

Requires a running Strata install ([releases](https://github.com/Niko1221/Strata/releases/latest)), Python 3.10+ and a bot token from [@BotFather](https://t.me/BotFather).

```bash
git clone https://github.com/Niko1221/strata-telegram-bot.git
cd strata-telegram-bot
python -m venv .venv && source .venv/bin/activate
pip install -e .
```

## Quick start

```bash
export STRATA_TELEGRAM_TOKEN='123456:ABC-your-botfather-token'
export STRATA_API_BASE='http://127.0.0.1:8080/v1'
export STRATA_ALLOWED_USERS='123456789'
strata-telegram-bot
```

Send the bot a message; it proxies to your local Strata and streams the answer back. Use `/id` to learn your Telegram user id.

As a library:

```python
import asyncio
from strata_telegram_bot.client import Message, StrataClient

async def main() -> None:
    async with StrataClient('http://127.0.0.1:8080/v1') as client:
        print(await client.list_models())
        print(await client.chat([Message('user', 'Explain quantization in one line')]))

asyncio.run(main())
```

See the environment variable table and compatibility notes in the Chinese section above — they apply here verbatim.

## Relationship to Strata

- **Positioning**: an ecosystem add-on, never a fork. Install instructions and model tables belong to the [main README](https://github.com/Niko1221/Strata).
- **Scope**: no inference, no quantization, no hardware support, no installer here.
- **Dependency direction**: this repo depends on Strata's local HTTP surface; Strata depends on nothing here.
- **Issues**: engine / model / hardware problems go upstream; bot problems belong here.

## Roadmap

Same list as the Chinese section: voice messages, image input, group mode, webhook mode, docker compose, `/stats`, Markdown rendering.

## License

MIT, see [LICENSE](LICENSE). Same as the main project.
