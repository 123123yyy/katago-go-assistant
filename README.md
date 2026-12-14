# KataGo 围棋 AI 实时屏幕透视指导助手

> [!WARNING]
> **免责与合规声明 (Disclaimer)**
> 1. **项目定位与非侵入性**：本项目仅作为**计算机视觉（OpenCV）、桌面无障碍交互与棋类 AI 集成技术的开源学习演示项目**，仅通过系统标准接口进行本地屏幕图像分析与界面叠加，**不读取、不修改、不注入任何第三方软件内存、进程或网络通信协议，亦不包含任何反检测或绕过风控机制**。
> 2. **用途限制与严禁作弊**：本项目仅限用于**个人围棋学习、本地离线人机陪练、AI 棋风研究与 SGF 复盘分析**。**严禁**将本工具（尤其是屏幕实时识别与 `AutoPlayer` 自动化交互模块）用于任何线上围棋平台（包括但不限于野狐、弈城、腾讯围棋、OGS、KGS 等）的真人对弈作弊、段位代打或任何破坏公平竞技与违反平台服务条款的行为。
> 3. **自动化模块专项声明**：`AutoPlayer` 模块仅用于本地离线棋盘测试、运动学轨迹研究与桌面 UI 自动化技术演示，禁止将其应用于任何在线竞技或商业平台。
> 4. **非商业与无技术支持声明**：本项目完全免费开源，作者不提供任何付费定制、代练或针对特定第三方平台的适配/使用指导。任何二次分发或违规使用行为均与原作者无关，由此引发的账号封禁、民事或法律后果由使用者本人全权承担。
> 5. **授权自动终止**：任何违反适用法律法规或第三方平台服务条款的使用行为，均不在本项目的授权范围内；一旦发生违规使用，使用者基于本仓库获得的许可与使用授权自动终止。
> 6. **第三方组件独立声明**：本仓库仅包含调度与界面源码，不包含 `KataGo` 引擎二进制文件及神经网络权重；第三方引擎、模型或用户自行导入的棋谱数据均由其原项目或提供方独立负责，本项目不对其输出准确性及衍生行为承担任何责任。
> 7. **合规响应**：如任何平台或权利人认为本项目存在合规或侵权疑虑，请通过 GitHub Issue 联系作者，作者将在核实后第一时间配合修改或下架。
> 8. **开源许可**：本项目基于 [MIT License](LICENSE) 开源，软件按“原样”（AS IS）提供，不附带任何明示或暗示的担保。
>
> *English Notice: This repository is strictly for educational, research, and local offline Go study/review purposes. It does not inspect, modify, or hook into any third-party client memory or network traffic. Using this software—including screen recognition or automated input—on online Go servers to gain an unfair advantage or violate Terms of Service is strictly prohibited. The author assumes no liability for any misuse.*

基于深度学习围棋引擎 **KataGo**、OpenCV 图像识别与 PySide6 开发的 Windows 实时屏幕透视围棋辅助与复盘工具。

---

## 🌟 核心特性

1. **自由矩形调整（彻底支持非正方形围棋盘）**：
   - 围棋盘通常非严格 1:1 正方形（实际规格垂直线距略大于水平线距，对弈软件窗口也常为任意矩形）；
   - **长宽 100% 独立自由缩放**：按住透明框的右边只调宽度，按住下边只调高度，拖动 4 个角自由任意拉伸；
   - 侧边栏提供独立的 `[宽度(W) +/- 5px]` 与 `[高度(H) +/- 5px]` 按钮，以及常用预设尺寸（如 `520×550`, `560×590`, `600×630`）；
   - 支持框选截图定位棋盘区域（`ScreenSnipOverlay`）。
2. **免手抖位置微调与四向边框内缩**：
   - 提供 `[▲ 上移]`、`[▼ 下移]`、`[◀ 左移]`、`[右移 ▶]` 及 `1px` 微调按钮；
   - 通过【上%、下%、左%、右%】独立内缩微调，清除木边框与 A-T / 1-19 坐标干扰，精准锁定 19×19 交叉点。
3. **100% 真实鼠标穿透（Win32 原生）**：
   - 按 **`F9`** 或点击【开启穿透下棋】：Windows 忽略所有上层像素检测，推荐点与文字上 100% 可直接穿透落子。
4. **多种标注样式与棋盘校对**：
   - 支持清爽光环、完整胜率/目数文字、十字准星等多种叠加显示样式；
   - 内置 `BoardInspectorWindow` 支持交互式识别结果核对与手动纠偏。
5. **三层解耦对弈模式（名家对弈 / 段位陪练 / 风格工坊）**：
   - **名家对弈**：内置棋风库（如柯洁、申真谞、李世石、褚赢等棋谱库 `sgf_data/`），结合不同比赛状态（大赛慢棋、敏捷快棋、逆境搏杀）；
   - **段位陪练**：支持 `20k ~ 9d` 人类模型拟人化陪练；
   - **风格工坊**：支持实利、战斗、脱先、AI 契合度、PDA 等参数自定义及自定义棋谱导入。
6. **AI 复盘与拟人自动落子**：
   - 内置 SGF 复盘分析窗口（`ReviewWindow` & `GameReviewWorker`），支持逐手胜率曲线与恶手分析；
   - 支持基于贝塞尔曲线轨迹的拟人化自动落子（`AutoPlayer`）。

---

## 📁 目录结构

```text
katago/
├── app/                    # 主程序与各功能模块 (PySide6 + OpenCV + KataGo IPC)
│   ├── main.py             # 应用主控入口
│   ├── capture.py          # 高速屏幕截图 (mss)
│   ├── detector.py         # 棋盘网格与黑白子识别 (OpenCV)
│   ├── katago_client.py    # KataGo Analysis Engine 通信客户端
│   ├── board_overlay.py    # 透明鼠标穿透叠加层
│   ├── sidebar_window.py   # 控制侧边栏
│   ├── board_inspector.py  # 棋盘识别校对窗口
│   ├── review_window.py    # SGF AI 复盘分析窗口
│   ├── ai_reviewer.py      # 后台复盘分析工作线程
│   ├── sgf_repertoire.py   # 棋谱库与三模式策略引擎
│   ├── sgf_downloader.py   # 棋谱下载器
│   ├── auto_player.py      # 拟人化自动落子控制器
│   └── config_manager.py   # 配置管理（自动生成 config/settings.json）
├── config/
│   └── analysis.cfg        # KataGo 分析引擎配置文件
├── sgf_data/               # 内置名家棋谱库
├── requirements.txt        # Python 依赖列表
├── start.bat               # Windows 一键启动脚本
└── start_silent.vbs        # Windows 静默无黑框启动脚本
```

---

## 🛠️ 环境配置与安装

### 1. 创建 Python 虚拟环境并安装依赖

建议使用 Python 3.10+：

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
```

### 2. 下载 KataGo 引擎与神经网络权重

由于引擎二进制文件与权重文件体积较大，本仓库不包含这些文件，请自行下载并放置到对应目录：

1. **KataGo 引擎**：从 [KataGo Releases](https://github.com/lightvector/KataGo/releases) 下载对应版本（如 CUDA / TensorRT / OpenCL 版），解压后将 `katago.exe` 及相关 DLL 放入 `katago_engine/` 目录。
2. **主分析权重**：从 [KataGo Training](https://katagotraining.org/) 下载 `.bin.gz` 模型权重（默认配置路径为 `models/kata1-b18c384nbt-s9996604416-d4316597426.bin.gz`）。
3. **人类风格权重（可选，用于段位陪练/名家模拟）**：下载 `b18c384nbt-humanv0.bin.gz` 放入 `models/` 目录。

> 首次启动时，程序会自动在 `config/settings.json` 生成默认配置，您也可以在界面中调整路径与参数。

---

## 🚀 启动方式

- **双击启动**：
  直接双击目录下的 **`start.bat`**（或静默无黑框版 **`start_silent.vbs`**）。

- **命令行启动**：
  ```powershell
  .\.venv\Scripts\python.exe -m app.main
  ```

---

## 🕹️ 快捷键说明

| 快捷键 | 功能 |
|---|---|
| **F9** | 开启/关闭【鼠标穿透】模式（穿透后直接下棋，关闭后可自由调整长宽高） |
| **Space (空格键)** | 立即截屏并触发 KataGo 计算 |
| **Esc** | 取消 / 恢复 |
