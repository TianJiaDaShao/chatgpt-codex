# 本机 Codex

在普通 ChatGPT 对话中把任务交给这台 Mac 上的 Codex。在官方 ChatGPT 桌面 App 的 Codex 左侧栏查看进度、追加指令、审批或停止。当前为个人单机部署。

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

## v0.3.0 任务与附件回传

关闭 Ego 时，派发后最多等 6 秒获取结果。长任务可以继续查询。启用 Ego 后，每次派发都会生成专用交付目录和回执码，纯文字任务也自动回传。可直接说「请截图并回传，收到后比较两个页面」。请让 ChatGPT 在回复中单独一行保留完整的 `CX` 回执码。

本机每 30 秒检查一次。任务完成后，Ego 用同一账号搜索回执码，搜索未命中时会检查最近最多四条对话。核对到唯一匹配的回执后，程序会以你的身份发送最终回复和交付目录中的文件。结果正文最多 12,000 字符。请只在你同意自动发送的个人账号启用。已实测 PNG、TXT 与 PPTX 混合回传。每次最多 4 个文件、合计 20 MiB，其他允许格式为 JPEG、WebP、PDF、DOCX、XLSX 和 CSV，尚未逐项验收。

回执需在网页中可见。若回执缺失、匹配不唯一或同一回合混入人工指令，自动交付可能停止。若发送后无法确认，状态为 `uncertain`，请查看原对话，程序不会自动重发。`sent` 表示页面中已找到交付消息。ChatGPT 是否完成回复仍需查看原对话。可在安装目录的 `delivery.log` 中排查搜索、上传、发送和历史核验阶段的错误。交付副本保留在 `state/outbox`，确认收到后可清理对应目录。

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

本机部署可在 `config.json` 中设置 `"new_thread_full_access": true`，让桥接新建的线程采用无文件沙箱和不请求终端审批的权限。此选项默认关闭，仅适用于信任对话发起方的个人部署。修改后重启桥接服务，设置仅应用于新建线程。

正式插件使用独立的 OpenAI Secure MCP Tunnel **Codex Personal Bridge**。专用运行密钥保存在 macOS 登录钥匙串，仅授予 Tunnels Read 和 Use。本机服务监听动态回环诊断端口。正式插件没有在公网暴露本机服务端口。

| 项目 | 位置 |
| --- | --- |
| 程序、状态、独立工作目录和日志 | `~/Library/Application Support/ChatGPT Codex Bridge/` |
| 用户级登录项 | `~/Library/LaunchAgents/local.chatgpt-codex.bridge.plist` |
| 钥匙串项目 | `local.chatgpt-codex.bridge` |
| Python 服务入口 | `service.py` |
| 队列与只读历史适配 | `scheduler.py` |
| 用户级安装脚本 | `macos/install-local.py` |

### 安装与升级

首次安装需要 macOS、官方 ChatGPT 桌面 App、Xcode 命令行工具、个人 Secure MCP Tunnel 及官方签名的隧道客户端。在仓库根目录运行以下命令，替换客户端路径和隧道 ID。随后在 ChatGPT 使用自己的隧道注册插件。

```sh
root="$HOME/Library/Application Support/ChatGPT Codex Bridge"
python3 macos/install-local.py --client /path/to/tunnel-client --tunnel-id tunnel_YOUR_ID
/bin/zsh "$root/set-runtime-key.zsh"
launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/local.chatgpt-codex.bridge.plist"
```

已有 v0.1 或 v0.2 部署请在没有任务派发时从新版源码目录执行以下命令，沿用原配置、钥匙串和任务记录。

```sh
root="$HOME/Library/Application Support/ChatGPT Codex Bridge"
cp scheduler.py service.py protocol.py delivery.py deliver.js "$root/"
launchctl kickstart -k "gui/$(id -u)/local.chatgpt-codex.bridge"
```

可选的自动回传需要 `~/.local/bin/ego-browser`，Ego 中须已登录发起任务的 ChatGPT 账号。在安装目录的 `config.json` 中保留 `state_dir` 并添加 `"ego_delivery": true`，重启桥接。首次启用时运行 `python3 macos/install-delivery.py`。停用时将该选项改为 `false` 并重启桥接，执行 `launchctl bootout "gui/$(id -u)/local.chatgpt-codex.delivery"`，再移除 `~/Library/LaunchAgents/local.chatgpt-codex.delivery.plist`。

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

1. 若已启用自动回传，先按上文停用。在 ChatGPT 移除个人「本机 Codex」插件。
2. 在 OpenAI Platform 撤销专用运行密钥并删除专用隧道。
3. 用 `launchctl bootout "gui/$(id -u)/local.chatgpt-codex.bridge"` 停止当前登录会话的服务，再移除对应 plist。
4. 用安装目录中的 `keychain-key delete` 清除专用钥匙串项目。备份需要保留的绑定、工作目录和日志，再移除安装目录。桌面会话仍由官方 App 管理。
