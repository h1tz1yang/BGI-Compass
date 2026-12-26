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

试试输入「雷神从 70 级升到 90 级，天赋 166 到 199，武器渔获 90 级」。加上第二名角色后，拖动卡片即可调整材料分配顺序。

| 页面 | 能做什么 |
| --- | --- |
| 养成 | 输入「最近不知道练谁」查看方案卡。连接模型后可以接着说「选第一个，再把体力改成 120」。 |
| 今日计划 | 核对策略、轮次、树脂上限和采集路线。零体力采集卡住最多重试一次，树脂变化无法核实时立即停止。 |
| 活动 | 比对剧诗当期阵容和角色池，按预计体力推荐补练人选，查看幽境排期。 |
| 准备 | 检查连接与路线，匹配战斗策略或预览并添加基础循环。可导入 GOOD 或扫码同步角色。 |

秘境默认 **1 次 · 40 原粹**。连续刷 2、3、4 次的上限分别是 80、120、160 原粹。幽境困难只领一次，按 20 原粹核验。两种任务都可手动改为 **1 浓缩（等值 60 原粹）**，仅限一次。实扣与确认值不符时立即暂停。

## 界面

| [浅色 · 养成](docs/assets/growth-light.png) | [深色 · 养成](docs/assets/growth-dark.png) |
| :---: | :---: |
| ![浅色材料清单](docs/assets/growth-light.png) | ![深色材料清单](docs/assets/growth-dark.png) |
| **五步引导 · 从已有角色出发** | **今日计划 · 执行前确认** |
| ![引导第 5 步](docs/assets/wizard.png) | ![四轮秘境与两条采集路线](docs/assets/today.png) |

<details>
<summary>剧诗备战 · 已有 19 / 22 人，接下来练谁？</summary>

![按预计体力排序的三名推荐角色](docs/assets/theater.png)

</details>

所有截图均来自隔离测试，角色、库存、排期和任务结果均为模拟数据。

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

关闭应用后，在项目目录运行 `python -B -X utf8 update_data.py`。独立版可运行 `runtime\python\python.exe -B -X utf8 update_data.py`。更新成功后重新打开应用即可。启动不会自动联网更新。

更新器读取 [Yatta](https://gi.yatta.moe/api/v2/chs/avatar) 的角色、武器、材料与秘境数据，用 [Genshin Optimizer](https://github.com/frzyc/genshin-optimizer/tree/master/libs/gi/dm/src) 的 ID 表匹配 GOOD 键。等级经验、剧诗名单与幽境赛季来自 [AnimeGameData](https://github.com/DimbreathBot/AnimeGameData/tree/main/ExcelBinOutput)，幽境可用时间和爆发期以[原神官网公告](https://ys.mihoyo.com/main/news/detail/168433)为准。图标来自 Enka Network 和 Yatta。

公共数据只写入 `game_data/public.json` 和 `ui/icons/`。角色或图标下载失败时旧数据仍可用。排期单独校验，手动导入的同类排期优先。独立版构建仅接受已核对哈希的公开快照，新版本数据需复核哈希后才能重新打包。

## 同步与隐私

- 启动、切回窗口和执行结束时，程序只在用户目录下的 Downloads、Desktop、Documents 及其直接子目录中查找不超过 2 MiB 的 JSON。发现更新的 GOOD 文件会提示，点击后才导入。原文件保持不变，文件内容不会上传。
- 在「养成」中点「刷新进度」可立即检查。配置米游社后，后台只读同步角色与装备，两次自动请求至少间隔 10 分钟。材料仍以导入或手动填写的库存为准。
- 规划界面仅监听本机回环地址。凭据由当前 Windows 用户加密保存，可在「准备」中清除。在线模型只在启用后使用，输入的规划文字会发给所选服务。请勿在目标中填写个人信息。
- 刷新不会操作游戏。执行前需逐次核对并确认，运行中可按 **F12** 急停。遇到未核验的结果，请先检查游戏内状态。

## 声明与许可

BGI Compass 是独立的第三方项目，与米哈游及 BetterGI 团队无隶属关系。请遵守游戏和相关服务的使用规则，并自行评估使用自动化功能的风险。

本仓库尚未指定开源许可证。游戏名称、图像和第三方资源的权利归各自权利人所有。截图仅用于说明功能。未经相应授权，请勿再分发第三方资源或包含这些资源的独立包。
