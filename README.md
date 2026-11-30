# usage-widget

Android 桌面透明小部件：显示 GLM Coding Plan 与 Codex（ChatGPT Plus）的剩余额度、进度与重置倒计时；可选第三行显示 Antigravity（Gemini）周额度（设备装有 `agy` CLI 时自动启用，未装则跳过该行）。

思路：数据源凭据只存在于服务端，聚合服务并行查询各数据源，输出一份经 token 鉴权的 JSON；手机小部件只做轮询与渲染，不含任何密钥。

```
App widget ──HTTP──> 聚合服务 ──┬── GLM 额度 API
                              └── codex app-server（JSON-RPC: account/rateLimits/read）
                              └─(可选)─ agy CLI
```

- `server/` — 聚合服务（纯 Python 标准库，缓存 + token 鉴权）。API key 经环境变量或服务端配置文件提供，也可选配 `proxy` 出网。
- `app/` — Java 零依赖小部件：周期刷新（可调）+ 点击立即刷 + 开机恢复；服务地址（主/备）与 token 在 App 设置页填写，或构建时经 `secrets.properties` 预填（见 example，不入库）。

运行要点：参照 `server/config.json.example` 准备服务端配置（随机 token），用 systemd user 服务拉起 `usage_server.py`；App 侧 `./gradlew assembleDebug`（aarch64 主机需自备 aapt2 wrapper）。

MIT
