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

Windows 上安装 Python 3.11+ 和 Node.js 22+，克隆后即可启动。应用只用标准库，离线规划无需账号、游戏进程或 BetterGI-MCP。

```powershell
git clone https://github.com/h1tz1yang/BGI-Compass.git
cd BGI-Compass
python -B desktop.py --smoke
python -B desktop.py
```

自检可跳过。首次启动点「跳过」即可输入养成目标。角色、武器和材料默认显示首字徽章，角色按元素着色。可选运行 `python -B fetch_icons.py` 下载高清图标到忽略的 `ui/icons/`，完成后重启。下载失败的图标继续显示徽章。

`core.js` 负责材料、库存、开放日和预算，`engine.js` 在本地运行规划并连接标准 IPC 管道。仅在执行确认后，`service.py` 才会部署本项目的单次入口 `host.js` 与规划模块。执行需要兼容的 BetterGI-MCP、背包物品计数和地图 OCR。未读到任一类树脂时中止，缺失数量不推定为零。

### 构建与测试

- `python -B -m unittest discover` 和 `node --test test_engine.js` 检查服务与引擎。浏览器回归另需 Chrome 和 Node Playwright，干净副本中运行 `python -B test_clean_clone.py`。
- `python -B build_portable.py` 用 Windows .NET Framework 编译启动器，首次构建会下载并核验 Python 与 Node.js。默认只带仓库内的公开数据和自绘图标。`--with-icons` 可另带本机已有的图标，仅供有权使用时选择。
- 若 `dist/BGI Compass/` 已含 `state/` 或额外文件，构建改写入同级的 `BGI Compass-1.0.0/`。若该目录也存在则停止，不覆盖用户数据。

### 更新公开游戏数据

本轮使用 **7.3** 公开数据快照（版本标记 `73F0`）。新增角色与武器按已收录的突破表计算。缺少公开消耗数据时会提示，排期有效性请在「活动」中核对。

关闭应用后，在项目目录运行 `python -B -X utf8 update_data.py`。独立版可运行 `runtime\python\python.exe -B -X utf8 update_data.py`。更新成功后重新打开应用即可。启动不会自动联网更新。

更新器读取 [Yatta](https://gi.yatta.moe/api/v2/chs/avatar) 的角色、武器、材料与秘境数据，用 [Genshin Optimizer](https://github.com/frzyc/genshin-optimizer/tree/master/libs/gi/dm/src) 的 ID 表匹配 GOOD 键。等级经验、剧诗名单与幽境赛季来自 [AnimeGameData](https://github.com/DimbreathBot/AnimeGameData/tree/main/ExcelBinOutput)，幽境可用时间和爆发期以[原神官网公告](https://ys.mihoyo.com/main/news/detail/168433)为准。图标来自 Enka Network 和 Yatta。

内置数据在 `data/catalog.json` 和 `data/public.json`。维护者可用 `generate_catalog.py` 从公开索引、突破和天赋表重新生成基础目录。`update_data.py` 只将通过校验的增量快照写入 `game_data/public.json`，失败时保留原数据。图标下载单独运行。排期单独校验，手动导入的同类排期优先。

## 同步与隐私

1. **默认优先 GOOD**。在引导第 4 步或「准备 → 账号角色同步」选择「扫描游戏画面」「导入最新 GOOD」或「导入文件」。内置扫描器通过 BetterGI-MCP 读取当前游戏画面，使用本机 Windows WinRT 简体中文 OCR。需手动翻页并核对识别结果，扫描器不操作游戏、不保存截图。已有 GOOD 文件可离线导入。
2. **本地文件检查**。启动、切回窗口或执行结束时，会在用户的下载、桌面、文档及一层子目录中查找不超过 2 MiB 的 GOOD JSON。发现更新时先提示，由你决定是否导入。原文件保持不变。
3. **米游社为备用**。仅在本次启动中主动使用并同步成功后，才会在后台更新角色与装备，自动请求至少间隔 10 分钟。发现较新的 GOOD 时优先提示，使用 GOOD 后停止米游社后台更新。米游社不更新材料库存。
4. **多轮自然语言规划**。默认用本地规则，可选 Ollama 或在线模型。启用模型后，所选服务会收到规划原话、角色池、目标、库存、排期等上下文及最近最多四轮已校验的规划参数。模型不可用或输出不合规时会尝试本地规则。请勿输入凭据或个人信息。

规划服务仅监听本机回环地址。米游社凭据和模型密钥由当前 Windows 用户的 DPAPI 加密保存，可在「准备」中分别清除。运行时可按 **F12** 急停。详见[使用说明](使用说明.md)。

## 声明与许可

BGI Compass 是独立的第三方项目，与米哈游及 BetterGI 团队无隶属关系。请遵守游戏和相关服务的使用规则，并自行评估使用自动化功能的风险。

本项目原创代码与自绘 SVG 采用 [MIT 许可证](LICENSE)。该许可不涵盖第三方数据、游戏素材或商标。游戏名称、图像和第三方资源的权利归各自权利人所有。截图仅用于说明功能。未经相应授权，请勿再分发第三方资源或包含这些资源的独立包。
