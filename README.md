# 本机 Codex

在普通 ChatGPT 对话中把任务交给这台 Mac 上的 Codex。在官方 ChatGPT 桌面 App 的 Codex 左侧栏查看进度、追加指令、审批或停止。当前为个人单机部署。

[打开「本机 Codex」插件](https://chatgpt.com/plugins/plugin_asdk_app_6b1bb6fb1c848191ba8e0f94b93151af) · [按标题交接验收](https://chatgpt.com/c/6b1bc099-17b8-83ea-aded-f8f0943208a6)

## 开始使用

在普通 ChatGPT 对话中输入 `@本机 Codex`，选中插件，再描述任务。首次派发会自动创建一个无项目的 Codex 会话，打开官方桌面 App，并由桌面运行时执行任务。日常使用无需打开终端或输入密钥。

| 想做什么 | 可以这样说 | 实际行为 |
| --- | --- | --- |
| 新对话派发任务 | 帮我用 Codex 做一次只读检查 | 自动创建无项目会话，默认使用独立空工作目录 |
| 继续当前任务 | 继续刚才的检查 | 同一 ChatGPT 对话默认续派到原 Codex 会话 |
| 读取已有会话 | 查一下「剧一打工仔」的进度 | 按标题读取近期状态和回复 |
| 接手已有会话 | 继续「剧一打工仔」，先检查待办 | 按标题派发到原会话，并将它设为当前 ChatGPT 对话的默认目标 |
| 另开会话 | 新建一条 Codex 会话，帮我检查另一个问题 | 自动创建新会话，旧会话仍可从桌面侧栏接管 |

标题有重名时，ChatGPT 会用工作目录和最近活动时间请你区分。找不到指定标题时会报告，不自动新建。已归档的会话可以查询，恢复后才可续派。你不需要知道 Thread ID。

新会话默认无项目，避免继承其他项目的预设。全局 Codex 配置仍然生效。需要归组时，可以在官方桌面侧栏把会话拖进项目。

## 查看进度与接管

- 在官方桌面侧栏点开相应 Codex 会话，即可看到原生执行进度，也可以直接追加指令、审批或停止。
- 普通 ChatGPT 也能查任务状态和结果。按标题的进度查询只读取最近三个回合的状态和回复。
- 桌面操作沿用当前线程的原生权限与审批规则。停止后如果桌面提示队列暂停，点「继续」即可恢复消费。队列收件不表示任务已经开始。
- 同一 ChatGPT 对话通过工具返回的绑定关联 Codex 会话。长对话丢失绑定时，直接说「继续『你的会话标题』」即可找回。

## 连接与排查

| 现象 | 检查 |
| --- | --- |
| ChatGPT 找不到插件 | 在普通 ChatGPT 新开对话，用 `@` 搜索「本机 Codex」。版本升级后，在插件设置刷新工具。 |
| 提示离线或无法连接 | 确认这台 Mac 已登录并在线，本机代理 `127.0.0.1:7897` 可用。离线时不缓存待派发任务。 |
| 提示已入队但没开始 | 在桌面打开该会话，查看队列暂停提示或审批请求。 |
| 按标题查不到 | 核对官方左侧栏的当前标题。读取范围是当前登录账号下的本机历史。 |
| 状态显示创建未确认 | 先看桌面是否已出现线程，再决定是否重试，避免重复派发。 |

## 本机部署

正式插件使用独立的 OpenAI Secure MCP Tunnel **Codex Personal Bridge**。专用运行密钥保存在 macOS 登录钥匙串，仅授予 Tunnels Read 和 Use。本机服务监听动态回环诊断端口。正式插件没有在公网暴露本机服务端口。

| 项目 | 位置 |
| --- | --- |
| 程序、状态、独立工作目录和日志 | `~/Library/Application Support/ChatGPT Codex Bridge/` |
| 用户级登录项 | `~/Library/LaunchAgents/local.chatgpt-codex.bridge.plist` |
| 钥匙串项目 | `local.chatgpt-codex.bridge` |
| Python 服务入口 | `service.py` |
| 队列与只读历史适配 | `scheduler.py` |
| 用户级安装脚本 | `macos/install-local.py` |

### 查看或重启服务

```sh
launchctl print "gui/$(id -u)/local.chatgpt-codex.bridge"
launchctl kickstart -k "gui/$(id -u)/local.chatgpt-codex.bridge"
```

### 本地检查

```sh
python3 -m unittest -v
```

服务使用 Python 3.9 及以上版本。在新线程中，官方 CLI 只执行固定的就绪回合；正式指令由 `codex queue` 交给已接管该线程的官方桌面运行时。线程索引、队列和历史通过 SQLite 只读访问，产品把自己的状态单独保存。Codex 更新后应复测按标题查找和续派。

### 停用和卸载

1. 在 ChatGPT 移除个人「本机 Codex」插件。
2. 在 OpenAI Platform 撤销专用运行密钥并删除专用隧道。
3. 用 `launchctl bootout "gui/$(id -u)/local.chatgpt-codex.bridge"` 停止当前登录会话的服务，再移除对应 plist。
4. 用安装目录中的 `keychain-key delete` 清除专用钥匙串项目。备份需要保留的绑定、工作目录和日志，再移除安装目录。桌面会话仍由官方 App 管理。

## 验收记录

- [正式版派发和结果读回](https://chatgpt.com/c/6b1bb71b-9fc8-83ea-aba4-8e92f98e3f98)
- [默认无项目、同会话续派及显式新建](https://chatgpt.com/c/6b1bb543-a430-83ea-b591-fc4951d98774)
- [按标题读取既有会话并续派测试线程](https://chatgpt.com/c/6b1bc099-17b8-83ea-aded-f8f0943208a6)
