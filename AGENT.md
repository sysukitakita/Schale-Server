# BAMX-Project Agent 工作说明

本文档用于交接后续 Agent。目标是把 `BAMX-Project` 从旧版日服 PC 私服原型，逐步升级为可验证、可维护的最新版日服 Windows 客户端兼容服务端。

## 1. 项目定位

- `BAMX-Project` 是面向 **日服《蔚蓝档案》PC/Windows 客户端** 的 Python 私服原型。
- 技术栈：Python 3.13、Flask、SQLite、mitmproxy、cryptography。
- 代理启动参数使用 `--mode local:BlueArchive.exe`，因此目标客户端是 Windows PC 版，不是 Android，也不是 Global Steam 版。
- 当前仓库约 34 个 Python 文件、约 1.2 万行代码，核心目录为：
  - `ba_server/`：协议网关、加解密、SQLite、ExcelDB 读取、Admin 面板和玩法处理器。
  - `ba_forward/`：mitmproxy 进程内重定向脚本。
  - `ba_utils/`：`global-metadata.dat` 补丁脚本及依赖。
- README 明确声明：**最新版客户端已经无法使用，当前仓库主要作为后续开发参考**。
- 仓库最后一个提交是 `e46432106f2f35eeab672ba5d65cefc3da00043d`（2026-04-16），此后没有维护记录。

## 2. 本次调研的核心结论

### 2.1 版本边界

- Global Steam 版《蔚蓝档案》与本项目不兼容：
  - Global Steam 使用 Nexon/Steam 登录、`com.nexon.bluearchivesteam`、Steam App `3557620`。
  - 日服 PC 版使用 Yostar 登录、`bluearchiveyostar.com`、Yostar PC 客户端结构。
  - `Shittim-Server` 是 Global Steam 专用，不能通过修改安装目录直接适配日服。
- `https://bluearchive.jp/` 是 Yostar 日服官方站点，不是 Global Steam 站点。

### 2.2 截至本次调研没有“开箱即用的最新版日服 Windows 服务端”

公开仓库中存在相关项目，但都存在明显限制：

| 项目 | 与目标的关系 | 主要限制 |
| --- | --- | --- |
| `suimin-1729/BAMX-Project` | 唯一直接声明支持日服 PC 版 Windows 的私服原型 | 最新版不可用、无测试、大量硬编码、多个玩法未实现 |
| `gucooing/BaPs` | 完成度较高的 Go 日服服务端，曾支持 `Japan 1.57.342681` | 原仓库已归档；最后 Release 为 2025-05；文档主要提供 Android 代理；版本已落后很多 |
| `466767686/Schale-GM-Toolkit` | 含日服 `1.75.479435` 的 Shittim 兼容补丁 | 完整验证链路是 Android arm64 + LSPosed，不是 Windows；服务端补丁可参考 |
| `arisu-archive/plana-protos` / `plana-dao` | 跟踪到日服 `1.75.479435` 的协议、DAO 与 FlatBuffers Go 模型 | 是模型与客户端组件，不是完整服务端 |
| `cc004/BlueArchiveAPI` | 早期 C# 协议实验项目 | 只有部分实现，实际代码停留在 2023 年，实用价值很低 |

结论：**有开发基础，但需要自行完成最新版日服 Windows 的协议迁移与联调；不能假设 clone 后即可运行。**

### 2.3 可复用的最新日服参考

- `Schale-GM-Toolkit` 的 `patches/shittim-server.patch` 基于 Shittim 提交 `4a5c56f`，已验证日服 `1.75.479435` 的部分行为：
  - `ek` multipart 字段携带客户端生成的 AES Key/IV；
  - RSA-OAEP 解包握手；
  - 新版协议 ID 和 DTO；
  - 日服 `Account_Auth` / `Account_LoginSync` 字段差异；
  - `MemoryLobbyIds` 等 JP 返回结构；
  - JP Excel Schema fallback。
- 该补丁只能当作参考实现；不要直接假设 Android 日服与 Windows 日服的所有启动、SDK、反作弊和补丁路径完全一致。
- `arisu-archive/plana-protos` 的 `version.txt` 与 `plana-dao` 均跟踪到 `1.75.479435`，适合用于字段对照、生成模型或建立协议回归样本。
- 已知较新的认证版本参考值为 `AuthCurrentVersion = 488412`、`GameVersion = 1.75.479435`，但实施前必须用实际目标客户端与抓包重新确认。

## 3. 当前代码实现与已知问题

### 3.1 代理层：`ba_forward/ba_forward.py`

- 监听范围为 `prod-gateway.bluearchiveyostar.com`、`prod-game.bluearchiveyostar.com`、`jp-sdk-api.yostarplat.com`。
- 只转发路径精确等于 `/api/gateway` 的请求到 `http://127.0.0.1:5000`。
- 当前实现存在限制：
  - 未覆盖登录、公告、CDN、Yostar SDK 等非 `/api/gateway` 请求；
  - host 列表中的 `jp-sdk-api.yostarplat.com` 通常不会命中所限制的 `/api/gateway`；
  - 新版客户端新增域名时必须通过抓包确认，不要凭旧列表猜测。

### 3.2 客户端补丁：`ba_utils/patcher.py`

- 假定目标公钥为 451 字节，并分成 150/150/151 三段。
- 使用硬编码旧公钥片段在 `global-metadata.dat` 中做字符串替换。
- 当前实现缺少：
  - 唯一匹配检查；
  - 文件备份与回滚；
  - 原子写入；
  - 对最新版 4096-bit RSA 或不同分块布局的适配；
  - 对元数据布局变化、签名校验和客户端更新的处理。
- `requirements.txt` 中没有列出 `patcher.py` 使用的 `colorama`，环境安装时需要核对。
- `ba_server/crypto.py` 会加载 `ba_server/private.pem`，但仓库当前未随提交携带该私钥；必须自行生成匹配密钥对，并确保客户端公钥被替换为对应公钥。

### 3.3 协议与加解密

- `ba_server/crypto.py` 实现旧版日服链路：
  - 首包使用 `Protocol 50001`；
  - XOR、GZip、RSA-OAEP(SHA-1)；
  - 一般请求：multipart `mx` → 10 字节头部 → XOR `0xD9` → GZip → AES-128-CBC → JSON；
  - 响应：AES-CBC 加密后返回。
- 需要重点验证最新版是否仍使用该头布局、XOR 常量、AES 长度、`ek` 字段及响应包装。
- `ba_server/main.py` 按数字协议 ID 硬编码分发；未知协议当前返回近似空响应。这种方式容易掩盖字段缺失，导致客户端在加载页或登录同步阶段直接卡死。
- 协议名映射来自旧版抓包，新增协议和改动字段需要重新生成/核对。

### 3.4 数据与版本

- `ba_server/data_manager.py` 内有硬编码 SQLCipher Key/License，并尝试从游戏安装目录加载 `sqlcipher.dll` 解密 `ExcelDB`。
- `ba_server/handlers/account.py` 中的 `CurrentVersion` 仍硬编码为 `415520`，明显落后于调研到的 `1.75.479435` / `488412` 参考值。
- `ba_server/_hardcoded_data.py` 体积很大，保存了任务、商店、角色、地图等旧版本静态数据；继续扩展它会增加升级成本。
- 最新版客户端的数据适配至少需要：
  - 重新获取并校验 SQLCipher Key；
  - 解析最新版 ExcelDB/FlatBuffers；
  - 更新活动、公告、卡池和资源索引；
  - 避免在业务代码中固化版本相关的静态行。

### 3.5 当前功能完成度

README 标注已实现或部分实现：

- 登录奖励、咖啡厅、日程、学生、编队；
- 制造舱、商店、募集、记忆大厅；
- 任务、剧情、悬赏通缉、特别委托、学园交流会；
- 总力战、大决战。

README 标注未实现或未完成：

- 社交、TailorMade 制造、MomoTalk、任务系统；
- 合同火力演习、战术对抗战、制约解除决战；
- 大多数活动内容。

## 4. 后续升级目标

### 4.1 首要目标

让**当前可获得的日服 Windows 客户端**完成以下链路：

1. 启动器/客户端不被补丁破坏；
2. 本地代理接管必要请求；
3. 50001 握手成功；
4. Yostar/账号登录成功；
5. `Account_Auth` 与 `Account_LoginSync` 不再出现反序列化错误；
6. 稳定进入大厅。

### 4.2 非目标

- 不尝试适配 Global Steam、Android、iOS 或其他发行版本。
- 不在没有真实客户端验证的情况下宣称“已支持最新版”。
- 不把游戏本体、官方资源包、账号令牌或未授权资源提交到仓库。

## 5. 推荐升级路线

### 阶段 0：冻结基线与建立观测

- 先保留当前仓库基线，创建开发分支或 tag。
- 准备一个可恢复的干净日服 Windows 客户端副本。
- 记录目标客户端版本、`global-metadata.dat` 哈希、核心 DLL 哈希、启动日志位置和代理日志。
- 将补丁前的 `global-metadata.dat` 备份；实现自动恢复路径。
- 建立最小抓包集：启动、SDK、握手、登录、`Account_LoginSync`、大厅首屏。

### 阶段 1：代理与客户端补丁

- 根据真实抓包补全需要重定向的域名和路径。
- 用内容签名扫描替代固定偏移/固定旧公钥替换。
- 加入“匹配数必须为 1”、备份、原子写入、状态文件和失败回滚。
- 处理证书信任、目标进程、启动器和可能的签名/完整性检查。
- 验收标准：客户端能稳定发出可被本地服务端读取的请求，停止服务端后能恢复原客户端文件。

### 阶段 2：握手、登录与大厅

- 先做独立编解码单元测试，再接 Flask。
- 对照 `Schale-GM-Toolkit` 的 JP 1.75 补丁和 `plana-protos` 的模型更新 `crypto.py`、`main.py`。
- 对每个未知协议记录完整上下文，并返回能通过客户端反序列化的最小响应；不要用空字典掩盖错误。
- 优先打通 `Account_Auth`、`Account_LoginSync` 和 `ServerInfo`。
- 验收标准：无未处理异常，客户端稳定进入大厅，可重复登录和退出。

### 阶段 3：数据层与协议模型

- 移除业务路径中的固定 `CurrentVersion` 和 SQLCipher 常量，改为配置/运行时探测。
- 用最新版 ExcelDB 校验 `data_manager.py`、`unit_excel.py`、`static_data.py`。
- 把硬编码响应迁移到协议名驱动的注册表；引入类型化模型或生成的 JSON Schema。
- 引入版本字段与兼容层，避免每个玩法处理器直接拼原始字典。
- 验收标准：学生列表、背包、商店、任务等常用数据从当前客户端资源正确读出。

### 阶段 4：逐个恢复玩法

- 先恢复最小可玩闭环：账号、学生、编队、抽卡、邮件、背包、咖啡厅。
- 再恢复关卡、任务、商店、总力战/大决战及活动。
- 每个玩法至少提供：
  - 请求/响应样本；
  - 正常路径测试；
  - 错误路径与未知字段测试；
  - 重启后的持久化验证。

### 阶段 5：维护机制

- 每次游戏更新后只记录差异，而不是全量重写处理器。
- 建立“客户端版本 → 协议变更 → 处理文件 → 测试样本”的变更日志。
- 增加冒烟测试：代理启动、握手、登录、进入大厅、关键协议回放。

## 6. 对后续 Agent 的工程约束

1. **先确认版本和平台**：任何结论必须说明对应的是日服 Windows、日服 Android、Global Steam 中的哪一个。
2. **不要直接修改原客户端文件**：补丁前必须有备份、状态记录、失败回滚和恢复命令。
3. **不要盲改常量**：`CurrentVersion`、SQLCipher Key、域名、密钥长度、AES/XOR 参数都必须由抓包或客户端资源验证。
4. **不要把未知协议当成功**：返回空响应前要确认客户端是否会在后续加载阶段崩溃。
5. **不要继续扩大 `_hardcoded_data.py`**：优先从 ExcelDB/协议模型生成或延迟读取。
6. **保持协议处理分层**：传输/编码、会话认证、字段映射、业务逻辑分离，便于单独测试和升级。
7. **增加回归测试**：优先为编解码、补丁扫描、登录同步和关键响应建立不依赖真实游戏进程的测试。
8. **保护敏感数据**：不要在日志中打印账号 Token、Cookie、完整私钥或用户凭据。
9. **不要把外部项目代码直接复制进来**：先核对许可证与来源；BAMX 和 BaPs 当前仓库均未声明明确许可证。
10. **所有兼容性声明都要以真实客户端冒烟测试为准**。

## 7. 本地运行与验证入口

当前旧版基础运行方式：

```powershell
# 服务端
cd E:\code_warehouse\git_clone\BAMX-Project\ba_server
py main.py

# 代理（需要先安装 mitmproxy，并启动 BlueArchive.exe）
cd E:\code_warehouse\git_clone\BAMX-Project\ba_forward
mitmdump -q --ignore-hosts "^(.*?\.)?geetest\.com:443$" --mode local:BlueArchive.exe -s ba_forward.py

# 旧版客户端元数据补丁
cd E:\code_warehouse\git_clone\BAMX-Project
py ba_utils\patcher.py
```

注意：这些命令描述的是旧基线；在完成升级前，不保证能连接当前最新版客户端。

## 8. 主要文件索引

- `ba_server/main.py`：Flask 服务、协议分发、网关入口。
- `ba_server/crypto.py`：MX 包编解码、RSA/AES/XOR/GZip。
- `ba_server/protocol_map.py`：协议 ID 到名称的映射。
- `ba_server/data_manager.py`：SQLCipher/ExcelDB 读取。
- `ba_server/handlers/`：账号、咖啡厅、关卡、学生、商店、 raid 等业务处理器。
- `ba_server/admin.py`：管理接口和后台页面。
- `ba_forward/ba_forward.py`：mitmproxy 重定向。
- `ba_forward/start.bat`：Windows 代理启动脚本。
- `ba_utils/patcher.py`：客户端 `global-metadata.dat` 补丁。
- `README.md`：项目旧状态和功能清单。

## 9. 开始开发前的检查清单

- [ ] 明确目标客户端的具体版本、构建号和可执行文件路径。
- [ ] 保存干净客户端副本并确认可恢复。
- [ ] 抓取最新版的启动/代理日志与网关原始请求。
- [ ] 找到当前 `global-metadata.dat` 中的公钥位点并验证扫描算法。
- [ ] 找到当前 SQLCipher Key 和 ExcelDB Schema 差异。
- [ ] 对照 `Schale-GM-Toolkit` 的 JP 1.75 服务端补丁列出协议差异。
- [ ] 确认 `ba_server/private.pem` 的生成与客户端公钥配对方式。
- [ ] 建立第一个解码/握手单元测试。
- [ ] 再开始修改业务处理器。

