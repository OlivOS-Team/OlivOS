# 功能测试与覆盖率

维护者在 [PR #209 的 review](https://github.com/OlivOS-Team/OlivOS/pull/209#issuecomment-5771809901)
要求构建时运行测试，失败时阻止继续构建。本目录统一使用 pytest；一个独立行为对应一个
`test_*` 函数，同一行为的格式、平台或输入边界使用参数化，不把所有功能串在一个大型流程里。

## 运行

使用 Python 3.11 和项目已有依赖。Linux/macOS：

```sh
python -m pip install '.[test]'
python -m pytest
```

Windows 同样安装 `.[test]`（`pywin32` 已由平台 marker 自动纳入基础依赖）。不需要真实机器人账号或平台凭据；文件写入测试临时目录，
平台请求使用替身，本地 HTTP/WebSocket 测试监听回环地址和临时端口。

Chrome 浏览器测试单独通过环境变量开启。Linux x64 和 Windows x64 CI 自动安装兼容的 Chrome 和 ChromeDriver：

```sh
OLIVOS_WEBUI_BROWSER=1 python -m pytest -m browser
```

PowerShell 使用 `$env:OLIVOS_WEBUI_BROWSER='1'` 后运行同一 pytest 命令。
已有浏览器/驱动可通过 `OLIVOS_CHROME_BINARY`、`OLIVOS_CHROMEDRIVER` 指定路径。
浏览器 fixture 在每个测试模块内复用同一个 Chrome 进程，并在用例开始前关闭遗留标签页；
这样既保持不同端口的页面隔离，也避免 Windows CI 连续启动浏览器造成随机超时。
唯一例外是 `browser_auth` 的重开用例：它需要通过 `ChromeSession` 显式重启一次 Chrome 来验证缓存恢复，不按每测试重复启动。
`ChromeSession` 创建会话遇到 renderer 断连类瞬态错误时会按退避重试最多三次，避免 Windows CI 重开浏览器偶发失败拖垮整个 job。
实例夹具在 `/api/health` 可用后还会等待 `/api/status` 的 `instance.ready`（上限与 booter 的
`_READY_TIMEOUT` 一致），确保浏览器交互开始前 core 已完成初始化。
浏览器登录统一走 `webui_test_support.login_ui`：登录初始化卡住时会刷新重试一次，
最终失败会带上登录页错误、按钮状态和地址，避免只看到无上下文的 TimeoutException。
原生 Tk 界面用例只在 Windows 运行，窗口保持隐藏；不启动托盘或真实协议程序。

浏览器用例的元素操作：

- 状态页每 3 秒轮询刷新，局部节点会被替换，测试不要跨语句保存 `WebElement`。
- 统一使用 `browser.click` / `hover` / `press` / `release` / `text` / `attribute`；
  `browser.find(...)` 返回按选择器重新定位的包装对象，读取时不会持有过期句柄。
- 需要传给 `execute_script` 时传选择器，由脚本内重新查询，不要传元素。
- 触屏用例使用真实 CDP 输入：检查弹窗防误触时，等滚动开始后抬指，收到 `scrollend` 再轻点；
  取消拖拽后重读当前坐标。验证横向滚动保留前，显式把移动端表格滚到非零位置。

## 覆盖率

```sh
python -m pytest --cov=OlivOS --cov-branch --cov-context=test \
  --cov-report=term --cov-report=xml:test-results/coverage.xml \
  --cov-report=html:test-results/html --cov-report=json:test-results/coverage.json \
  --junitxml=test-results/junit.xml
python tools/coverage/coverage_summary.py test-results/coverage.json test-results/junit.xml
```

HTML 入口为 `test-results/html/index.html`，可查看每个文件执行过/未执行的行、缺失分支，
以及经过该行的测试上下文。XML 供覆盖率工具读取，JSON 用于统计，JUnit XML 提供通过、失败、
错误、跳过数量和失败用例清单。
CI 中各平台先上传 `coverage.json` 与 `junit.xml`，再由单独的 summary job 下载后运行
`python tools/coverage/coverage_summary.py --combined test-summary`，在同一个 job summary 中生成
跨平台测试统计总表、覆盖率总表、跨平台合计以及可折叠的平台明细。

统计范围为整个 `OlivOS/` Python 代码，含未执行的协议适配器和平台专用代码。
仅排除第三方内置库、二进制/图片内嵌数据和生成的 `staticData.py`，不排除难测的业务代码。
Python 覆盖率不计量 JavaScript；WebUI 前端覆盖率由真实浏览器用例通过 Chrome DevTools Protocol
单独采集，详见下一节。
不同平台的报告分别保存，不能简单平均成一个全平台覆盖率。

### WebUI JavaScript 覆盖率

前端覆盖率使用 V8 Precise Coverage，不修改生产静态资源。只有同时开启浏览器测试和覆盖率开关时才会采集；
默认测试不会增加这项开销：

```powershell
$env:OLIVOS_WEBUI_BROWSER='1'
$env:OLIVOS_WEBUI_COVERAGE='1'
python -m pytest -m browser
```

采集结果先写入 `test-results/frontend-coverage/raw/*.json.gz`，再使用 Node 22 转换：

```sh
npm ci --prefix tools/frontend_coverage
npm test --prefix tools/frontend_coverage
node tools/frontend_coverage/report.mjs \
  --raw-dir test-results/frontend-coverage/raw \
  --static-root OlivOS/webUI/static \
  --out-dir test-results/frontend-coverage
```

输出包括 `coverage-final.json`、`lcov.info`、`html/index.html` 和
`frontend-coverage-summary.json`。CI 在 `ubuntu-latest` 与 `windows-latest` 分别生成前端覆盖率；
summary job 会把 WebUI JavaScript 覆盖率作为独立栏目展示，不与 Python 覆盖率合成一个百分比。
每次开启覆盖率的 pytest 会话都会先清空 `raw/`，避免上一次运行的数据混入本次报告；
即使一个脚本都没有采集到，报告也会生成并标记 `incomplete`，不会把缺失数据当成完整覆盖。

当前范围为 `OlivOS/webUI/static/app.js` 与 `theme.js`。`timezone-cities-zh.js` 是静态数据，
`service-worker.js` 属于独立 Service Worker target，插件页面脚本属于插件作者代码，均不在首期范围。
V8 block 分支数据仅作为参考，暂不设置硬性门槛；先积累稳定基线，再评估改动行覆盖率或逐文件门槛。

2026-11-25（北京时间）本地前端基线（Windows、Chrome 157、117 条 browser 用例）：
行覆盖率 **86.02%**（4278/4973），函数覆盖率 **92.54%**（236/255），
V8 block 分支参考 **92.53%**（1401/1514）。报告识别并去除了 106 条页面重载产生的残缺重复脚本记录，
避免残缺记录把未执行行误判为已覆盖。该基线来自本机 Chrome，CI 的 Ubuntu 与 Windows 结果分别作为对应平台的权威基线；
浏览器版本变化可能造成小幅波动。

2026-11-21 本地基线（Windows、Python 3.11、默认离线功能测试，不启用浏览器用例）：
**3378 项通过，85 项跳过**。语句覆盖率 **65.24%**（22872/35056），
分支覆盖率 **50.99%**（6720/13180）。该数字包含本轮新增的 API 路由、adapter 出站、
协议传输、启动运行时、IOStream、libBooter、原生 GUI 辅助函数和 QQ 官方机器人公共 SDK 用例；
它不是远端 Linux/ARM64 CI 的执行结果，也不包含真实浏览器用例对 JavaScript 的验证。

当前先建立真实基线，不设置未经评估的全仓库百分比门槛。后续改良优先顺序：

1. 新缺陷先添加能够失败的回归测试，再修复，保留能验证用户行为的断言。
2. 根据缺失行/分支报告补齐常用 SDK 的发送请求、错误响应、超时和连接重试。
3. 补充启动调度、协议进程停止与重建、原生账号编辑的完整交互。
4. 核心模块基线稳定后，评估分模块覆盖率门槛，避免单纯用导入、常量断言或扩大排除项提高数字。

## 功能与用例映射

| 功能范围 | 测试文件 | 检查内容 |
| --- | --- | --- |
| 发行包 HTTPS 根证书 | `test_release_ca.py` | 两套安装入口均拒绝陈旧 certifi。三个平台构建后、上传前离线核对 PEM 与 Requests 默认 CA 包一致，且 OpenSSL 可以加载其中的根证书。可在相同构建目录使用构建解释器运行 `python tests/test_release_ca.py pyinstaller`（或 `nuitka`、`pack`）。 |
| 账号配置 | `test_accounts.py` | 保存/读取、启停过滤、身份隔离、安全读取、端口分配 |
| 消息结构 | `test_messages.py` | CQ/OP、OneBot V12、Milky、文本/提及/媒体/轻应用转换、无效输入 |
| 消息结构扩展 | `test_messages_extended.py` | 全部 PARA 段往返、OBV12/Milky 解析、CQ/OP 转义、未知段与畸形中间值 |
| 插件调度 | `test_plugin_dispatch.py` | 调用顺序与优先级覆盖、热重载、阻断、平台过滤、异常捕获、未知账号和重载请求 |
| 插件分账号启用 | `test_plugin_accounts.py`、`test_webui_navigation.py` | 黑名单默认全启用、按账号过滤、全禁仍加载 init、不参与阻断、menu 通配 hash 放行、热重载与坏文件清空回退、脏条目拦截、控制总线异常 503、revision 归一化、401 鉴权、前端早到 WS 重载竞态与弹窗代际/焦点/角标回归及两入口浏览器用例 |
| 插件 WebUI 资源 | `test_opk_webui_lifecycle.py` | 源码/OPK、路径与 namespace、init 资源、重载/卸载、文件占用、越界和链接限制 |
| OPK 与 WebUI 插件文件管理 | `test_opk_management.py` | 安全校验、单层套娃规范化、加载诊断与精确来源、上传限额、批量预检/提交、覆盖去重、并发版本与路径保护 |
| 账号与 SDK 边界 | `test_adapters.py` | 20 个适配器的账号映射、OneBot 消息/通知/请求、虚拟终端、活动时间、QQ webhook 验签 |
| 全部 SDK 事件 | `test_sdk_events.py` | 全部 20 个事件入口的事件映射、文本转换、不支持输入及后续恢复；新增 SDK 漏测检查 |
| 协议连接 | `test_onebot_connection.py` | 反向 WebSocket 认证、断开后取消另一任务及连接计数 |
| API 事件路由 | `test_api_event_routing.py` | `reply`/`send`/查询/管理动作的跨平台支持矩阵、未支持平台不串路由、远程模式短路 |
| Adapter 出站 API | `test_adapter_api_contracts.py`, `test_adapter_api_extended.py` | OneBot/KOOK/小黑盒/Milky 的 URL、鉴权、请求体、成功与错误响应、异步受理和返回归一化 |
| 协议传输循环 | `test_adapter_transports.py` | Link/Host/Webhook/Poll 的入站帧、出站控制包、停止、异常帧、队列与重连路径 |
| WSGI 桥接与终端 HTTP 服务 | `test_wsgi_bridge.py` | aiohttp→Flask 桥接的 GET/POST、端口释放、绑定失败、TLS SNI 多证书与虚拟终端 postapi 回复/停止 |
| QQ 官方扫码绑定 | `test_qqguild_qr_bind.py`、`test_webui.py`、`test_native_accounts.py`、`test_webui_navigation.py` | 离线 QQ 端点、AES-GCM 解密与一次性交付、过期/取消、认证与禁止缓存、快捷落盘与编辑草稿、授权链接来源校验与 UTF-8 编码、点击跳转不关闭会话与后台断网保留、切回前台再执行结果提示与页内重复账号确认、移动按钮触控尺寸与对齐、二维码按需加载与提示、回前台轮询去重与在途补查、退出清理和终端扫码隔离 |
| QQ 官方机器人消息 | `test_qqguildv2_messages.py` | 图片卡片、合并转发、未知卡片类型与无效图片回退 |
| QQ 官方机器人发送重试 | `test_qqguildv2_send_retry.py` | 按错误码分档重试（长度/服务端异常最多重试三次，超时/5xx/429 不重试）、重试与拆段占用被动回复额度、长度降级为纯文本并按字节拆段、内联标签不被切断 |
| QQ 官方机器人主动消息限流 | `test_qqguildv2_proactive_rate.py` | Bot 与接收方的滑动窗口、并发抢额、重试和富媒体直发扣额、平台限频不换格式重发 |
| QQ 官方机器人被动回复规则 | `test_qqguildv2_passive_rules.py` | 群消息 `msg_id` 私聊回复发送者（仅限发送者本人）、群内与单聊共用同一个次数上限、群主/管理员 50 次与普通成员 5 次、11253 兜底、60 分钟有效期 |
| QQ 官方机器人被动候选池 | `test_qqguildv2_passive_pool_index.py`, `test_qqguildv2_pool_routing.py` | 群/单聊隔离与到期排序、低活跃会话保护、并发争抢最后一次、逐凭据回退、无主动授权仍优先借池、空池回退主动、退群后延迟消息不回填池、图文复用同一发送路线及结果未知不重发 |
| QQ 官方机器人群缓存 | `test_qqguildv2_store.py`, `test_qqguildv2_group_cache.py` | JSON 迁移幂等、跳过非法文件及无有效文件时保留目录、SQLite 淘汰、接口权限禁用及群级退避 |
| QQ 官方机器人用户资料 | `test_qqguildv2_user_info.py` | 缓存优先、缺昵称才打获取用户基本信息、失败不编数据、头像自拼、群名片按群、40011033 未成年人模式按 miss、缺昵称回落稳定占位名 |
| QQ 官方机器人自身 openid | `test_qqguildv2_self_openid.py` | 文件命中零请求、种子群切换、权限禁用与事件字段兼容 |
| QQ 官方机器人图文卡片 | `test_qqguildv2_card_messages.py` | 群聊/单聊 `msg_type=8` 图文卡片发送、字段校验、indeAPI 入口与被动回复降级 |
| QQ 官方机器人按钮 | `test_qqguildv2_interactions.py` | 回调按钮投递、群/单聊/频道上下文、原始数据、自动 ACK 与去重、并发/队列上限与过期、异常恢复、被动回复及异常载荷 |
| QQ 官方机器人分享链接 | `test_qqguildv2_share_links.py` | 请求构造、输入限制与服务端失败响应 |
| QQ 官方机器人公共 SDK | `test_qqguildv2_common_contracts.py` | 同一 AppID 换密钥后重新取令牌，新凭据请求失败不回退到旧令牌，同一凭据仅回退到未过期令牌；payload/API 模板、查询与撤回、消息缓存、分片上传参数、键盘/卡片校验和原始响应包装 |
| QQ 官方机器人 Markdown 图片 | `test_qqguildv2_media_images.py`, `test_qqguildv2_markdown_images.py` | 素材接口请求、重复图片去重、自动图文转 Markdown、临时素材清理、不确定发送结果与上传失败回退 |
| QQ 官方机器人 Markdown 图片显示尺寸 | `test_qqguildv2_markdown_images.py` | CQ/OP 尺寸搬运、单边按比例补齐、非法值警告但正常发送、逐图覆盖与原图上传、无像素上限、上传失败回退、显式 image_sizes 校验不变 |
| 图片尺寸兼容性 | `test_qqguildv2_markdown_images.py` | 不带尺寸的 CQ/OP/PARA/OBV12 输出逐字不变、OneBot V11 msg/para 出口置空显示尺寸 |
| QQ 官方机器人 Markdown 排版 | `test_qqguildv2_markdown_blank_lines.py` | 空行补 U+200B 占位（引用/列表/围栏/分割线/标题不补，表格两侧补）、围栏闭合口径、无外层竖线的表格、幂等、日志预览与三条回退路径不残留占位 |
| QQ 官方机器人入群申请 | `test_qqguildv2_join_request.py` | 入群申请标志解析与构造、审批接口参数校验、星号导入下私有工具函数的可见性 |
| QQ 官方机器人群状态/公告与全量事件 | `test_qqguildv2_group_20261211.py` | 群基本信息 30 QPS 与群主回写、群公告全量分页与循环游标护栏、bot_state 管理员权限项与只读缓存、4 类群状态/角色事件与被动限额即时更新、全量事件外推（`platform_event`/`lifecycle`/`group_admin`）及 2026-11-27 撤回语义联动 |
| QQ 官方机器人戳一戳与群事件迁移 | `test_adapter_business.py`、`test_qqguildv2_group_20261211.py` | 单聊、群 @ 和全量群消息统一投递 `poke`，双入口去重、戳自己与其他成员、原路回复、旧开关下线及接收范围变更的事件回复 |
| 协议启动器 | `test_protocol_booters.py` | Windows 启动器日志路由、NapCat 配置生成，不运行外部程序 |
| 外部程序启动器 | `test_libbooter_support.py` | 启动器分派、账号修复文件、旧 GBK 压缩包、假子进程与假服务器；仅 Windows 运行，不运行 NapCat/go-cqhttp |
| 数据存储 | `test_user_database.py`, `test_legacy_config.py` | SQLite 持久化/隔离/并发/序列化，以及旧用户/群配置接口 |
| 输入流缓存 | `test_iostream.py` | pickle 读写、缓存创建与清理、损坏文件、只读和并发边界 |
| 启动与辅助功能 | `test_boot_and_metadata.py` | 配置合并、启动顺序、元数据、本地化、资源定位、更新请求、系统代理解析与进程终止边界 |
| 启动契约矩阵 | `test_boot_contract_matrix.py` | 45 个唯一模型 type、18 个控制 action、配置补丁路径与非 init 模型类型；代码分支与契约矩阵不一致时失败 |
| 配置校验 | `test_boot_config_api.py` | 配置装载、补丁合并、`model_option`/`model_required`、`validate_boot_config` 必需字段与引用错误 |
| 模型装配基线 | `test_boot_model_baseline.py` | 全部 45 个 type 的启动装配、Proc 名/模式、按账号扇出、辅助线程、一次性步骤与阻塞 UI |
| 控制与事件基线 | `test_boot_control_baseline.py`, `test_boot_event_baseline.py` | restart/stop/force、按需 webview 页面、system.event 顺序、未知事件与 type_event 停止扇出 |
| 模型与生命周期 API | `test_boot_model_api.py`, `test_boot_runtime_api.py`, `test_boot_config_api.py`, `test_boot_event_api.py` | 处理器注册表、BootContext 模式/启停 seam、配置装载器、事件包序列 |
| 启动器与标准流恢复 | `test_booter.py`, `test_stdio_recovery.py` | 独立启动器重启/更新握手、POSIX 更新交接标准流脱离旧终端、死 pty/EIO 标准流探测净化与 `processing` 子进程启动兜底 |
| 架构门禁 | `test_boot_architecture.py` | 45 个 handler 覆盖契约矩阵、无内联 type/action 分支、handler 不绕过生命周期 seam |
| 启动运行时 | `test_boot_runtime.py` | 启动装配、按账号/模型创建进程、控制包路由、停止与清理，全部使用假进程和假队列 |
| 启动 CLI 与入口 | `test_boot_cli.py`, `test_main_entry_baseline.py`, `test_startup_error.py` | argparse/未知参数/`--version`、main.py 参数透传、import 失败兜底、`python -m OlivOS` 与 pip console script 元数据 |
| 打包 hook | `test_hook.py`, `test_build_packaging.py` | 单一 hook 的 CLI 运行时标记、未装 extend 时的可选依赖容错与显式收集清单、Windows GUI release 的 `NullOutput` 标志与 spec 生成值 |
| 本地化 | `test_l10n.py`, `tools/lint/l10n_check.py` | 目录键/占位符/重复源、语言切换与回退、`--lang`/环境变量/配置、子进程语言传播、CLI 中英文帮助 |
| 日志 | `test_logging.py` | 文本清理、队列满、等级过滤、文件批量写入、GUI 转发 |
| 原生终端 | `test_native_terminal.py` | 坏历史记录、特殊字符串、控件异常、限频与轮转、后续记录继续显示 |
| 原生账号管理 | `test_native_accounts.py` | 托盘入口、编辑草稿隔离、新建/修改/删除、保存与热重载总线 |
| 原生 GUI 辅助函数 | `test_native_gui_helpers.py` | Tk 树控件、账号列表、发布控制包；Windows 使用隐藏窗口，非 Windows 跳过 |
| 原生插件管理 | `test_native_plugins.py` | 生效顺序展示、用户/默认优先级标签、修改/置顶/置底/恢复默认与热重载 |
| WebUI 后端 | `test_webui.py` | HTTP/WS 认证、账号保存与状态（含版本号、版本简称及内嵌统计快照）、日志与终端、插件事件、优先级编辑、监听端口和重启反馈 |
| WebUI 账号管理 | `test_webui_account_list.py`、`test_webui_navigation.py`、`test_webui.py` | 打开、取消、确认页内删除及保存均保持滚动；按 ID/AppID、实际昵称和协议分类搜索/筛选；在线后补查昵称、配置与登录身份匹配、分类菜单失效处理；触屏滑动不弹下拉框；QQ 绑定只填草稿、显示绿色成功提示并由用户确认保存 |
| WebUI 登录 | `test_webui_auth.py` | 凭据生命周期、并发登录、重启、错误提示、短暂断网和跨标签退出 |
| WebUI 密码与本机管理 | `test_webui_passwords.py` | scrypt 存储、密码长度下限与两次输入校验、旧令牌迁移及中断恢复、终端重置、本机 IPC 权限、一次性凭证和在线连接撤销 |
| WebUI 托盘密码 | `test_native_webui_passwords.py` | 一次展示窗口的选中与复制、取消不修改、无需旧密码的本机重置 |
| WebUI 导航 | `test_webui_navigation.py` | 分组、重名、页面保活、消息回包、关闭、刷新恢复、响应布局（含吸顶页头、仪表盘版本卡、统计卡片窄屏与深浅主题）、侧栏短滑/快甩/反向取消、插件导航行防误点、时区标签与内嵌页宿主顶栏右滑、插件表格左端右滑与双向滚动、iframe 与控件手势隔离、运行状态栏目顺序、运行时长整秒补零平滑推进、通知 toast/历史与未读状态、主题定义与行为模块（令牌注入、mount/update/unmount 生命周期）、外部主题卡片（来源徽标、删除按钮、刷新提示条与刷新按钮）、参考主题（经典/青果先锋/Fluent/青果科技/青果新粗野派/仪表/终端/浓郁智能/真·浓郁智能/战术终端/PRTS 终端/Metro 磁贴）、明暗专用模式限制与布局不变性、外部链接、优先级编辑 |
| WebUI 主题包 | `test_theme_bundle.py`、`test_theme_api.py`、`test_webui.py` | 主题源目录完整性、源码路由按需生成 bundle、生成物不入 Git、主题 CSS 作用域、`--split` 拆分、宿主无主题专属内容、设置中心适配契约；插件主题库 `./themes/` 的标准化安装/更新/卸载接口（来源归属、用户主题冲突、内置 ID 保护、原子回滚、控制包通知）、合并渲染（内置在前、来源字段、无效条目跳过）、`/static/themeData.js` 合并与 `DELETE /api/themes/<id>` 删除接口、`themes_changed` 事件发布 |
| Logo 与图标资源 | `test_logo_assets.py` | WebUI/PWA 方形 Logo 与 maskable 图标尺寸及安全留白、Windows ICO 与 Logo 像素一致、内嵌 favoricon base64 与 ICO 字节一致 |
| 系统设置核心与 CLI | `test_boot_settings_api.py`、`test_boot_cli.py` | 23 项设置注册表默认值一致性、四层校验（语法/结构/子对象完整性/风险告警与危险变更）、敏感 token 检测不脱敏、原子写入与 `.webui-backup` 备份、环境变量覆盖、`--config-list/--config-get/--config-set/--config-reset/--config-validate/--config-import` 无启动绕行与 revision 冲突退出码 |
| WebUI 设置中心（API 与浏览器） | `test_webui_settings.py`、`test_webui_settings_browser.py` | `/api/settings*` 鉴权与 auth revision 校验、表单与 Raw JSON 保存/确认门禁/冲突 409、损坏修复备份、自定义配置路径透传；浏览器验证分段条滑动指示器与键盘切换、公网访问向导与待重启横幅、上报地址实时预览与证书折叠、双语言分离、环境变量覆盖、插件自动重载总闸与时间芯片、防失联确认弹窗聚焦与门禁、Raw JSON 行列跳转/一键补全/告警与危险确认/敏感 token 原样读写、6 张独立设置跳转卡片、4 种重启恢复弹窗模式与 12 套主题桌面/移动端无溢出及主题导语/页码渲染 |
| WebUI 环境配置 | `test_webui_environment.py` | 监听覆盖、无效输入、端口 0 与实际监听地址 |
| 插件消息桥 | `test_webui_plugin_template.py` | 宿主菜单事件、浏览器 payload、会话隔离回包，无相邻仓库依赖 |
| WebUI 统计 | `test_statistics.py` | 流量计数聚合、控制包上报、分钟速率、全卷磁盘聚合、性能采样与历史边界、psutil 降级、出站去重及插件异常计数 |

SDK 最低覆盖统一放在 `test_sdk_events.py`，参数化测试名称会显示具体 SDK。
覆盖 OneBot V11/V12、Milky、虚拟终端、QQ Guild/V2、Discord、Telegram、Fanbook、
DoDo Poll/Link/EA、KOOK、黑盒语音、B站直播、OPQ、米游社大别野、Red、hackChat 和钉钉。
每个入口都实际执行 SDK 事件构造、`OlivOS.API.Event` 分发和消息转换；网络访问被禁止，
需要远端查询的机器人/成员资料通过缓存或查询替身提供，不替换事件转换函数。
未知事件应被忽略，后续正常消息仍可处理；DoDo EA 没有事件类型字段，改测不合法的消息记录。
对不存在相同功能的平台，不强行套用 QQ 分享链接或其他平台特有接口测试。

这是必要功能的回归集合，不代表所有平台接口和实际连接场景均已验证。
真实平台登录、外部可执行文件安装、服务端协议变化、完整网络重连和完整桌面操作仍有覆盖缺口。
`IOStream` 已覆盖基本的 pickle 读写、缓存清理和异常输入；真实历史数据迁移、长期运行下的文件占用与
跨平台路径差异仍需单独验证。新增难测模块用例统一使用临时目录、假进程、假队列、本地回环服务或
隐藏窗口，不启动真实平台、NapCat/go-cqhttp 或可见桌面程序。

## 旧测试取舍

- 保留已跟踪的认证、导航、OPK 和环境测试；把浏览器大流程拆成独立功能用例。
- 纳入原先被 `.gitignore` 忽略的 WebUI 后端与 QQ 分享/卡片测试；修正旧网页 URL、
  缺失的资源声明和文本换行假设；去除对工作目录下真实配置文件的依赖。
- 旧模板测试依赖仓库旁边的 `OlivOSPluginTemplate`，不能在干净 checkout 运行。
  用自包含的消息桥测试替换，OPK 加载与挂载交给已有生命周期测试，避免重复。
- 移除调用不存在的 `sync_plugins` 的三个草稿测试。当前默认启动顺序先创建 WebUI、后启动插件，
  由启动顺序和真实广播转发测试覆盖；没有为了让旧断言通过而新增生产接口。
- 原始本地测试在整理前已做恢复备份；缓存、覆盖率数据与测试报告保持忽略，测试源码不再忽略。

## CI 与构建关系

`lint.yml` 与 `test.yml` 是可复用 workflow，也支持手动触发。常规构建
`build.yml` 先执行 Lint 门控，再按平台并行调用 `test-platform.yml`（`test-windows` / `test-linux` /
`test-macos`，每个平台覆盖 x64 与 ARM64 两个 runner），各平台 build 只等待对应平台 test
成功后再启动；新增平台测试门控 `all-test-windows-success` / `all-test-linux-success` /
`all-test-macos-success`（分别校验对应平台测试，跳过视为失败），各平台 build 只依赖对应平台
门控而不是直接依赖测试；`test-summary` 汇总全部平台测试与覆盖率，`all-test-success` 汇总三个
平台测试门控与汇总 job，required check 名称及其他门控依赖保持不变。`test.yml` 复用 `test-platform.yml`
运行全量 6 平台并附带汇总，供 `build-dispatch.yml`、`testpypi-publish.yml` 与手动触发按原行为使用。
自动 CI 由
`build.yml` 触发，Lint 与 Test 不再单独响应同一次 push 或 PR，以免重复执行。测试失败时仍上传
失败报告；某一平台测试失败不影响其他已通过测试平台的 build 启动，但整体门控仍失败。
`build.yml` 在版本 tag（`*.*.*` 与 `*.*.*-*.*`，含 beta/rc 预发布）下于 `all-build-publish-success`
门控之后增加 `build-pypi` → `publish-pypi`（与 `release-draft` 并列）经 Trusted Publishing 发布 PyPI；
`testpypi-publish.yml` 收缩为手动 `workflow_dispatch` 的 TestPyPI 验证入口，保留 Lint → Test → 发布门禁；
两者构建 job 复用 `.github/actions/build-pypi-dist`（版本校验、生成 WebUI 资源、`python -m build` +
`twine check`、上传 artifact），发布 job 保留在各自 workflow；两者均拆分为 build/publish 两个 job 并使用 `pypi`
environment，不再使用长期 token；预发布 tag 会把 `[project].version` 覆写为对应 PEP 440 预发布版本。
保留上游新合并的 Linux ARM64 构建与产物发布逻辑。
`all-*-success` 门控失败时会通过本地薄适配层 `.github/actions/detect-runner-retry` 按 stage 映射
job 匹配规则（测试阶段匹配 `test-(windows|linux|macos) / Functional tests (`）并调用共享 action
`OlivOS-Team/ci-retry@v1`，判断本阶段叶子 job 是否均因托管 runner 未分配
取消或 runner 失联失败；源 run 完成后由独立的 `ci-retry.yml` 复核并重跑对应 job。`merge_group` 失败时
额外通过 GraphQL `RemovedFromMergeQueueEvent.reason` 确认是 `failed_checks` 而非 `manual` 等人工移出，
再使用 GitHub App token（`CI_RETRY_APP_CLIENT_ID` 变量与 `CI_RETRY_APP_PRIVATE_KEY` secret）重新加入
合并队列。`ci-retry-merge-queue.yml` 还会监听 `merge_group` 的 `destroyed` 事件，在 PR 晚于源 run 完成
才被移出队列时补判并重新入队。识别、分类、新鲜度、尝试次数、重跑与重新入队逻辑及其单测已迁至共享 action
仓库 `OlivOS-Team/ci-retry`，本仓库仅保留 stage → job 正则映射。

测试矩阵：Python 3.11，Linux x64（含 Chrome）、Windows x64（含 Chrome）、Linux ARM64、Windows ARM64、
macOS Intel/Apple Silicon。不表示已在每个旧 Python 构建版本上运行测试。
测试范围按平台裁剪：完整 Selenium 浏览器套件只在 `ubuntu-latest` 运行；`windows-latest` 只保留登录认证、
账号列表与实例启动的浏览器冒烟；`test_api_event_routing.py` 与 Node 前端 harness 只在 `ubuntu-latest` /
`windows-latest` 运行，其余 ARM/macOS 平台通过 `OLIVOS_CI_REDUCED=1` 跳过；其余纯 Python 套件、
Windows 原生 GUI 与 Python 覆盖率仍按原矩阵全平台运行。
发布权限和发布动作沿用已有 workflow，测试只需仓库只读权限。

## Adapter 通用业务测试

test_adapter_business.py 以 adapter_test_support.py 中的能力矩阵为依据，为现有 SDK 生成通用业务用例。
能力矩阵同时声明入站业务和出站方法；测试只为声明存在的能力生成参数，
不支持的组合不会创建测试，也不会用大量 skip 掩盖差异。

- test_sdk_events.py 与业务测试共用同一套 SDK 平台表、消息/通知 builder 和离线网络守卫。
- 入站按 adapter 能力覆盖群/私聊消息、成员增减、禁言、撤回、请求、戳一戳、lifecycle/heartbeat。
- 出站覆盖群/私聊回复与主动发送，以及删除消息、群/成员查询、禁言、踢人、请求处理和退群等接口。
- Event -> pluginAPI -> 插件回调 -> reply 闭环覆盖群消息、私聊消息和群成员增加事件。
- 出站测试只替换 adapter 的 event_action 边界，不替换 Event、事件转换或消息解析。
- 新增 adapter 或能力时，应同步补充矩阵、payload builder 和运行期 event_action 契约。
- 明确无法覆盖的组合写入 exemptions 并记录原因；例如 Milky 事件上报 sdk=onebot，
  而 API.Event 当前按 sdk=milky 路由出站，矩阵将该差异登记为显式例外。
- Telegram 的成员变更分支当前会被前置消息分支截断，因此矩阵不声明该能力；
  若 adapter 修复该映射顺序，再补入站 case 即可自动生成测试。

快速验证：

```powershell
python -m pytest tests/test_adapter_business.py -q
```
