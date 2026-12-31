<p align="center">
  <img src="docs/assets/compass.svg" width="88" alt="BGI Compass">
</p>
<h1 align="center">BGI Compass</h1>
<p align="center"><strong>面向《原神》的桌面养成规划与自动刷取助手 · Apple 液态玻璃双色界面</strong></p>
<p align="center">
  <img alt="Version" src="https://img.shields.io/badge/version-v2.0.0-0a84ff?style=flat-square">
  <img alt="Platform" src="https://img.shields.io/badge/platform-Windows%20x64-1c1c1e?style=flat-square">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-30d158?style=flat-square">
  <img alt="Standalone" src="https://img.shields.io/badge/dependencies-Python%203.11%2B%20%7C%20Node.js%2022%2B-5e5ce6?style=flat-square">
</p>
<p align="center">
  <a href="#功能展示">功能展示</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="docs/功能总览.md">功能总览</a> ·
  <a href="docs/使用说明.md">使用说明</a> ·
  <a href="docs/CHANGELOG.md">更新记录</a> ·
  <a href="https://github.com/h1tz1yang/BGI-Compass/releases/latest">下载最新版</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/growth-dark.png">
  <img src="docs/assets/growth-light.png" alt="BGI Compass 液态玻璃养成主页">
</picture>

<p align="center"><sub>上图为深/浅色自适应预览，随 GitHub 主题自动切换。所有截图均来自隔离演示数据。</sub></p>

---

## 核心亮点

- **完全独立开源**：自研规划引擎与公开 JSON 数值表（7.3 数据快照：124 名角色、246 件武器、最新剧诗与幽境排期），`git clone` 即可启动，无历史资源包依赖。
- **全软件自然语言指令**：在顶部输入「`雷神从 70 级升到 90 级，天赋 1/6/6 到 1/9/9，武器渔获 90 级`」「`我想打最新的剧诗`」「`帮我配个挂机队`」「`自动扫描背包`」「`检查更新`」，支持在线模型、本地 Ollama 与离线规则无感回退。
- **多方式角色与背包同步**：默认优先 **GOOD**（接入 `GGScannerOCR` 角色/武器导出 + 自带常驻高速 WinRT OCR 角色/背包/摩拉扫描 + 本地自动发现）；备用支持 **米游社扫码登录**（DPAPI 加密、遇 `1034` 弹官方人工滑块窗口）。
- **只读角色圣遗物详情**：米游社与 GOOD 双来源读取五部位已穿戴圣遗物（套装激活概览、等级、主副词条与强化次数），全程只读。
- **挂机配队、策略与路线一键备齐**：从已同步角色池透明打分推荐 1–3 套 4 人挂机队；一键从 BetterGI 官方仓库订阅通用战斗策略与魔物/特产路线（SHA-256 校验、只增不覆盖，不自造战斗循环）。
- **安全执行与一键更新**：默认 `1 次 · 40 原粹`，可选 `1 浓缩（60）`、最高 **`5 次 · 200 原粹`**；开打前仅保留一次确认弹窗，内置 8 类故障诊断、有限自愈与 `F12` 急停，支持应用内一键从 GitHub 检查并更新最新版。

---

## 功能展示

### 1. 液态玻璃双色养成工作台

浅色晨曦与深色星夜主题，无框透明新月标志，按北京时间 **04:00 换日**判断今日可刷秘境并智能排序，底部操作坞支持 `40 / 60 / 80 / 120 / 160 / 200` 档位。

| 浅色模式 · 晨曦 | 深色模式 · 星夜 |
| :---: | :---: |
| ![浅色养成工作台](docs/assets/growth-light.png) | ![深色养成工作台](docs/assets/growth-dark.png) |

### 2. 角色圣遗物详情（`v1.3.0` 只读） & 挂机配队推荐（`v0.9.0`）

米游社或 GOOD 同步后可直接查看五部位圣遗物主/副词条与强化次数；准备页基于你的真实账号角色池推荐带盾/奶的 4 人自动战斗队并匹配现成官方策略。

| 圣遗物五部位详情（只读） | 自动战斗挂机配队推荐 |
| :---: | :---: |
| ![雷电将军圣遗物详情](docs/assets/artifacts-dark.png) | ![挂机配队推荐](docs/assets/afk-team-light.png) |

### 3. 自动扫描全角色 & 自动扫描背包（含提速模式）

支持 16:9 归一化比例自动翻页（15 秒切回游戏倒计时、一键标准 UAC「以管理员重启」、`Esc`/`F12` 急停），并保留手动翻页只读模式。

| 自动扫描全角色 | 自动扫描背包（提速 · 仅扫缺口） |
| :---: | :---: |
| ![自动扫描全角色](docs/assets/autoscan-dark.png) | ![自动扫描背包](docs/assets/bag-scan-dark.png) |

### 4. 活动备战、自然语言方案卡 & 应用内一键更新

| 剧诗备战与幽境倒计时 | 模糊需求方案卡 |
| :---: | :---: |
| ![活动与剧诗备战](docs/assets/theater.png) | ![自然语言方案卡](docs/assets/nl-options-dark.png) |

| GGScannerOCR 与应用内一键更新（`v1.2.0`） | 五步首次引导 |
| :---: | :---: |
| ![GGScannerOCR 与检查更新](docs/assets/updater-dark.png) | ![五步引导](docs/assets/wizard.png) |

<details>
<summary>查看更多：执行前单次确认弹窗 & 干净克隆无图标降级态</summary>

| 今日计划 · 单次确认弹窗 | 干净克隆态（无本地图标缓存自动显示渐变徽章） |
| :---: | :---: |
| ![执行确认弹窗](docs/assets/today.png) | ![干净克隆无图标降级态](docs/assets/clean-clone-dark.png) |

</details>

---

## 快速开始

### 方式一：从源码运行（推荐开发者）

Windows 上只需 **Python 3.11+** 和 **Node.js 22+**，克隆后零额外第三方包即可直接启动：

```powershell
git clone https://github.com/h1tz1yang/BGI-Compass.git
cd BGI-Compass
python -B desktop.py --smoke
python -B desktop.py
```

- 缺失本地 `ui/icons/` 时自动显示美观的首字/元素色渐变徽章（零 404）；可选运行 `python -B scripts/fetch_icons.py` 拉取高清图标到 `.gitignore` 忽略的 `ui/icons/`。
- 首次打开可跳过五步引导，直接离线规划；需要自动刷取时再安装或连接 BetterGI-MCP。

### 方式二：Windows x64 独立版

已有完整独立版文件夹时，解压到可写目录，双击 `BGI Compass.exe` 即可运行（内置 Python 与 Node.js，请保持整个文件夹结构完整）。从 v1.3.x 或更早版本首次升级时，请先按[目录迁移说明](docs/使用说明.md#从旧版升级)操作。v1.4.0 起可在「准备 → 检查更新」里更新，重启后生效。

---

## 安全边界与已知限制

- **执行安全**：脆弱/须臾树脂、圣遗物强化/分解与稀缺材料消耗默认关闭；任何自然语言指令均无法绕过单次确认弹窗；仅明确零体力的采集路线卡住最多自动重跑 1 次，树脂差额不明（`resin_uncertain`）立即停机禁止重试；运行中按 **F12** 急停。
- **战斗策略**：只匹配 BetterGI 官方仓库订阅或本地 `User/AutoFight/` 现成 `.txt` 策略，不自造战斗循环脚本；采用推荐挂机配队后仍需在游戏内手动切到该队伍。
- **同步与隐私**：规划服务仅监听本机回环地址，凭据与模型 Key 由 Windows DPAPI 加密保存，可随时清除。米游社接口遇 `1034` 会弹出官方可见验证页由用户本人手动滑完，不自动求解或绕过验证码。
- **仍待更多实机反馈**：不同分辨率客户端下自带背包连续扫描的点击/滚动延迟校准、`GGScannerOCR` 导出范围（不含养成材料）以及实际领奖扣费流程。

---

## 目录与架构

```text
BGI-Compass/
├─ desktop.py       桌面入口，也可运行「启动 BGI Compass.cmd」
├─ ui/              本地网页与静态资源
├─ src/             Python 服务，resources.py 统一管理版本与资源路径
│  └─ engine/       JavaScript 规划引擎与单次任务宿主
├─ data/            公开数据快照、默认配置和映射表
├─ scripts/         数据维护与独立版构建
├─ tests/           Python、Node.js 与浏览器回归测试
└─ docs/            使用说明、更新记录与截图
```

```mermaid
flowchart LR
    UI["ui/"] -->|本机 HTTP| D["desktop_app.py"]
    D -->|会话与授权| S["service.py"]
    S -->|JSON| E["engine.js"]
    E -->|离线规划| C["core.js"]
    E -->|确认后下发任务| M["BetterGI-MCP"]
```

离线规划无需连接游戏。执行前，服务层复核计划和一次性授权，执行后核对回执。工作区保存在 `state/`，可选扫描工具放在 `tools/ggscanner/`，两者均不随应用更新覆盖。

## 构建、测试与数据更新

- **测试**：`python -B -m unittest discover -s tests`、`node --test tests/test_engine.js`、`python -B tests/test_clean_clone.py`（浏览器回归需 Chrome 与 Node Playwright，请在没有本地图标和增量数据的全新克隆中运行）。
- **更新公开数据**：关闭应用后运行 `python -B scripts/update_data.py`（数据来自 Yatta、Genshin Optimizer、AnimeGameData 与原神官方公告）。
- **构建独立版**：`python -B scripts/build_portable.py`（可选 `--with-icons` 带上本地已缓存图标）。默认构建会避开已有工作区。关闭程序后，可运行 `python -B scripts/build_portable.py --sync` 同步到 `dist/BGI Compass/`，清理旧版根目录程序副本并保留本地状态和图标。

---

## 声明与许可

BGI Compass 是独立的第三方项目，与米哈游及 BetterGI 团队无隶属关系。请遵守游戏和相关服务的使用规则，并自行评估使用自动化功能的风险。

本项目原创代码与自绘 SVG 采用 [MIT 许可证](LICENSE)。游戏名称、角色图像与第三方数据归各自权利人所有。
