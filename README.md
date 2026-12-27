<p align="center">
  <img src="docs/assets/compass.svg" width="96" alt="BGI Compass">
</p>
<h1 align="center">BGI Compass</h1>
<p align="center">把原神角色的养成目标、材料缺口和今天能刷的秘境放在一起。</p>
<p align="center">
  <a href="#快速开始">快速开始</a> ·
  <a href="使用说明.md">使用说明</a> ·
  <a href="CHANGELOG.md">更新记录</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/growth-dark.png">
  <img src="docs/assets/growth-light.png" alt="雷电将军与香菱的养成目标、材料库存和今日可刷秘境">
</picture>

## 从一个目标开始

在「养成」输入 `雷神从 70 级升到 90 级，天赋 1/6/6 到 1/9/9，武器渔获 90 级`，按回车预览。拖动角色卡可以调整主练顺序，共用库存按顺序分配，只扣一次。

| 页面 | 可以做什么 |
| --- | --- |
| 养成 | 查看材料缺口和今日可刷秘境。试着说「最近不知道练谁」，从方案卡中选择目标，再接着说「把体力改成 120」或「加上采集」。 |
| 今日计划 | 核对秘境、轮次、树脂上限、战斗策略和采集路线。勾选确认后才能执行。 |
| 活动 | 按当期剧诗的元素、特邀角色和等级门槛核对人数，按预计树脂推荐补练角色，查看幽境赛季与爆发期。 |
| 准备 | 优先用 GOOD 同步进度，检查 BetterGI-MCP、游戏窗口与权限，匹配本机已有的战斗策略。 |

**今日可刷秘境按北京时间 04:00 换日。** 秘境默认每次 40 原粹，可连续刷 1 至 5 次，最多 200 原粹。幽境困难仅一次，按 20 原粹核验。两者都可改为一次使用 1 个浓缩树脂，等值 60 原粹。预算按每天自然恢复 180 点估算，不代表实际掉落或完成日期。

**自动备齐**先查其他本机安装，再查询 [BetterGI 官方脚本仓库](https://github.com/babalae/bettergi-scripts-list) 的敌人与魔物、地方特产目录。程序按完整目录名匹配材料和掉落来源，每种缺口只补一条可用路线。下载仅接受 `route_pins.json` 中已核验的路径和 SHA-256。仓库新增或改动的文件需要重新核验后才能自动导入。

**战斗策略**只匹配 BetterGI 脚本仓库订阅或本地 `User/AutoFight/` 中已有的 TXT。缺少策略时请先订阅或导入，再点「重新检查」。程序不会编写战斗循环。

**8 类故障诊断与有限自愈**覆盖弹窗遮挡、界面定位、采集卡住、战斗超时、OCR 识别、树脂待核对、环境异常和未知异常。执行时只对确认零消耗且满足恢复条件的卡住采集路线重试一次。领奖或树脂差额无法核实时立即暂停，需人工核对。

## 界面

采用 Apple 液态玻璃风格，提供浅色、深色和跟随系统三种设置。支持相应系统偏好的浏览器可减少动效或关闭透明效果。底部操作坞独立于滚动内容。

| [浅色 · 养成](docs/assets/growth-light.png) | [深色 · 养成](docs/assets/growth-dark.png) |
| :---: | :---: |
| ![浅色材料清单](docs/assets/growth-light.png) | ![深色材料清单](docs/assets/growth-dark.png) |
| **五步引导 · 从已有角色出发** | **今日计划 · 执行前确认** |
| ![引导第 5 步](docs/assets/wizard.png) | ![四轮秘境与两条采集路线](docs/assets/today.png) |

<details>
<summary>剧诗备战 · 已有 19 / 22 人，接下来练谁？</summary>

![按预计体力排序的三名推荐角色](docs/assets/theater.png)

</details>

截图来自隔离测试，角色、库存、排期和任务结果为演示数据。旧截图中的按钮和门槛以当前界面为准。

## 快速开始

### Windows x64 独立版

已有完整独立版时，将整个文件夹解压到可写目录，双击 `BGI Compass.exe`。首次使用可跳过引导，直接离线规划。需要实际执行时，再连接 BetterGI-MCP 并核对权限。只复制启动程序无法运行。

### 从源码运行

准备 Python 3.11+ 和 Node.js 22+。本仓库不分发第三方规划引擎和游戏素材。运行前需要自行取得有权使用、与白名单匹配的「角色养成一条龙Pro版」资源包，放在仓库的上一级目录，保留原始文件名。没有该依赖时，单独克隆仓库无法启动完整应用。

```powershell
python -B build.py
python -B desktop.py --smoke
python -B desktop.py
```

首次构建会在本地生成规划资源，已有匹配资源时跳过第一行。若需要角色和材料图标，运行 `python -B fetch_icons.py` 后重启。图标通过网络按需获取，缺失时界面使用文字占位。

### 更新公开游戏数据

本轮使用 **7.3** 公开数据快照（版本标记 `73F0`）。新增角色与武器按已收录的突破表计算。缺少公开消耗数据时会提示，排期有效性请在「活动」中核对。

关闭应用后，在项目目录运行 `python -B -X utf8 update_data.py`。独立版可运行 `runtime\python\python.exe -B -X utf8 update_data.py`。更新成功后重新打开应用即可。启动不会自动联网更新。

更新器读取 [Yatta](https://gi.yatta.moe/api/v2/chs/avatar) 的角色、武器、材料与秘境数据，用 [Genshin Optimizer](https://github.com/frzyc/genshin-optimizer/tree/master/libs/gi/dm/src) 的 ID 表匹配 GOOD 键。等级经验、剧诗名单与幽境赛季来自 [AnimeGameData](https://github.com/DimbreathBot/AnimeGameData/tree/main/ExcelBinOutput)，幽境可用时间和爆发期以[原神官网公告](https://ys.mihoyo.com/main/news/detail/168433)为准。图标来自 Enka Network 和 Yatta。

公共数据只写入 `game_data/public.json` 和 `ui/icons/`。角色或图标下载失败时旧数据仍可用。排期单独校验，手动导入的同类排期优先。独立版构建仅接受已核对哈希的公开快照，新版本数据需复核哈希后才能重新打包。

## 同步与隐私

1. **默认优先 GOOD**。在引导第 4 步或「准备 → 账号角色同步」选择「扫描游戏画面」「导入最新 GOOD」或「导入文件」。内置扫描器通过 BetterGI-MCP 读取当前游戏画面，使用本机 Windows WinRT 简体中文 OCR。需手动翻页并核对识别结果，扫描器不操作游戏、不保存截图。已有 GOOD 文件可离线导入。
2. **本地文件检查**。启动、切回窗口或执行结束时，会在用户的下载、桌面、文档及一层子目录中查找不超过 2 MiB 的 GOOD JSON。发现更新时先提示，由你决定是否导入。原文件保持不变。
3. **米游社为备用**。仅在本次启动中主动使用并同步成功后，才会在后台更新角色与装备，自动请求至少间隔 10 分钟。发现较新的 GOOD 时优先提示，使用 GOOD 后停止米游社后台更新。米游社不更新材料库存。
4. **多轮自然语言规划**。默认用本地规则，可选 Ollama 或在线模型。启用模型后，所选服务会收到规划原话、角色池、目标、库存、排期等上下文及最近最多四轮已校验的规划参数。模型不可用或输出不合规时会尝试本地规则。请勿输入凭据或个人信息。

规划服务仅监听本机回环地址。米游社凭据和模型密钥由当前 Windows 用户的 DPAPI 加密保存，可在「准备」中分别清除。运行时可按 **F12** 急停。详见[使用说明](使用说明.md)。

## 声明与许可

BGI Compass 是独立的第三方项目，与米哈游及 BetterGI 团队无隶属关系。请遵守游戏和相关服务的使用规则，并自行评估使用自动化功能的风险。

本仓库尚未指定开源许可证。游戏名称、图像和第三方资源的权利归各自权利人所有。截图仅用于说明功能。未经相应授权，请勿再分发第三方资源或包含这些资源的独立包。
