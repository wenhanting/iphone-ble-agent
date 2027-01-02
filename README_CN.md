<p align="center">
  <img src="docs/assets/hero-banner.jpg" alt="iPhone-BLE-Agent — 30 元让 AI 操控真 iPhone" width="100%">
</p>

# iPhone-BLE-Agent（中文指南）

**用一块 30 元的 ESP32-S3 开发板，给任意视觉大模型装上“物理蓝牙键鼠手”操控真实 iPhone。**

*免越狱 · 零手机外挂 · 标准蓝牙复合键鼠（直连苹果原生辅助触控）· 微弧自然手势 · Set-of-Mark 视觉定位*

[English README](./README.md) · [**⚡ 浏览器 10 秒一键在线刷机**](https://wenhanting.github.io/iphone-ble-agent/) · [**🤖 甩给 AI 自动装机指南 (AGENTS.md)**](./AGENTS.md) · [**💡 提需求 / 硬件适配**](https://github.com/wenhanting/iphone-ble-agent/issues/new/choose) · [**💬 讨论区**](https://github.com/wenhanting/iphone-ble-agent/discussions)

---

## 为什么要做这个项目？

iPhone 对第三方触控注入封锁极严。相比越狱或不稳定软件方案，**iPhone-BLE-Agent** 100% 走苹果官方原生支持的 **蓝牙指针（辅助触控）+ 蓝牙物理键盘（BLE HID）** 协议：

```text
+-----------------------+    JSON 动作指令    +---------------------------+
|   任意视觉大模型       | ------------------> |   电脑端控制引擎           |
| (GPT/通义/DeepSeek..) |                     |   Set-of-Mark + 本地 OCR  |
+-----------------------+                     +-------------+-------------+
                                                            | USB 串口 115200
                                                            | OTG 或 COM/TTL 双口
+-----------------------+   USB / AirPlay     +-------------v-------------+
|   真实 iPhone         | ------------------> |   ESP32-S3 (约¥30)        |
|   (免越狱/零插件)      | <================== |   v2.1 复合键鼠固件        |
+-----------------------+    加密蓝牙 HID      +---------------------------+
                             微弧变速手势
```

### 核心特性

1. **OTG + COM/TTL 双口直通（`v2.1.0`）**：插板子任意一个 Type-C 口都能刷机与通信，回执自动回到发指令的串口，小白再也不怕插错口。
2. **单芯片蓝牙复合键鼠 + 多手机可改名**：同时暴露鼠标（`Report ID 1`）与标准物理键盘（`Report ID 2`）；已开启 Scan Response，支持通过串口 `NAME <名称>` 自定义最长 24 位蓝牙名（存入 NVS，重启生效），一台电脑可同时接多块板子控制多台 iPhone。
3. **自然微弧运动引擎（`motion.h`）**：
   - **滑屏（`NDRAG`）**：非对称 Minimum-Jerk（最小急动度）变速曲线 + 二次贝塞尔大拇指微弧 + 随机毫秒微抖动，告别死板直线；
   - **精准点击（`TAP` / `goto_logic`）**：保持恒定线性步速，并记录相对光标位置减少频繁撞左上角 `HOME` 归零，支持可选微偏抖动（`jitter_px`）。
4. **多机型屏幕标定预设**：内置全面屏（`646×1400`）与 16:9 老款宽屏（`788×1400`）参数预设，支持独立 JSON 标定文件覆盖与 `--slot` 槽位防误碰保护。
5. **不污染电脑剪贴板的安全输字**：纯英文/拼音走 `TYPE` 物理敲键；macOS 下中文支持苹果「通用剪贴板」+ 蓝牙 `Cmd+V` 1 秒输入，粘贴完自动还原原剪贴板。
6. **跨 App 通用视觉操控 + 高危刹车闸门**：本地 OCR 编号框 + 100px 标尺网格，兼容任意 OpenAI 格式视觉大模型；遇到付款、密码、验证码、删号或公开发布自动停手待确认。
7. **零门槛浏览器在线刷机**：打开网页 10 秒刷入 `v2.1.0` 固件，无需装 Arduino。

### v2.1.0 更新日志
- 新增 OTG（`Serial`）与 COM/TTL（`Serial0`）双串口同步支持；
- 开启 BLE Scan Response（`adv->enableScanResponse(true)`），彻底修复自定义长蓝牙名（如 `iPhone-BLE-Agent-2`）溢出导致不广播的问题；
- 新增 `NAME [label]` 指令与 `flash.py --ble-name <名称>`，同一份预编译固件可给多台手机分配不同蓝牙名；
- `agent/hw.py` 支持 `slot` 多机隔离、`expected_name` 防串板校验、`classic16x9`（`788×1400`）标定预设与连续相对移动降频归零；
- `agent/screen_window.py` 支持 `--slot` 多窗口（UxPlay 动态端口 `-p 0`）；
- **无线投屏避坑**：部分 16:9 老款 iPhone 在抖音首页等全屏视频流下会触发苹果隔空视频模式（两侧黑边无 UI），切到「我/消息」页或改用 USB QuickTime 镜像即可恢复完整画面。
- **老用户升级提示（`v2.0 → v2.1`）**：刷完若看到 `connected=1 encrypted=1` 但 `ready=0`，在 iPhone「设置 → 蓝牙」断开重连一次（或忽略此设备重新配对）即可重新激活键鼠通道。

---

## 30 元硬件选购避坑清单

| 物品 | 推荐型号 | 避坑提示 |
|---|---|---|
| 核心板 | **ESP32-S3-N16R8**（16MB Flash + 8MB OPI PSRAM，双 Type-C 口） | 淘宝/拼多多约 ¥28–35；v2.1 起插 `COM/TTL` 或 `OTG` 任意一口均可刷机和控制 |
| 数据线 | 支持数据传输的 Type-C 线 | Mac 若用双头 C-to-C 线直插认不到串口，请换 **USB-A 转 C 数据线 + 转接头/扩展坞** |
| 手机 | 任意 iPhone（iOS 15+） | 需开启「设置 → 辅助功能 → 触控 → 辅助触控（小白点）」 |

---

## 3 分钟快速上手

> **直接交给你的 AI Agent 自动搞定（推荐）**：  
> 把 ESP32-S3 插上电脑，直接把仓库链接发给 Claude Code / Codex / Cursor / OpenClaw，说一句：  
> *「拉取 `https://github.com/wenhanting/iphone-ble-agent`，按 `AGENTS.md` 自动装环境、刷入我的 ESP32-S3 固件，并一步步带我配对蓝牙和开投屏小窗。」*

### 第一步：10 秒刷入固件（网页点一下 或 AI 命令行一键刷）
- **方式 A（网页点一下）**：把板子的 `COM/TTL` 或 `OTG` 口插上电脑，用 Chrome / Edge 打开 [**https://wenhanting.github.io/iphone-ble-agent/**](https://wenhanting.github.io/iphone-ble-agent/)，点「连接串口并一键刷入 v2.1 固件」；
- **方式 B（命令行 / AI Agent 一条命令自动刷）**：
  ```bash
  git clone https://github.com/wenhanting/iphone-ble-agent.git && cd iphone-ble-agent
  python3 -m venv .venv && source .venv/bin/activate
  pip install -r requirements.txt
  python agent/flash.py
  ```
- 刷完后板载 RGB 灯会**蓝灯慢闪**，命令行会自动握手确认 `fw=2`。

### 第二步：iPhone 蓝牙配对与一键验机
1. iPhone 打开「设置 → 辅助功能 → 触控 → **辅助触控**」，确认「执行触摸手势」已打开，「跟踪灵敏度」调至约 **75%**；
2. iPhone 打开「设置 → 蓝牙」点击 **`iPhone-BLE-Agent`** 配对，板载灯变**绿灯常亮**；
3. **实体键防呆测试**：直接短按板子上的 `BOOT` 键，手机屏幕会立刻执行一次自然微弧上滑。

### 第三步：打开投屏小窗并启动 AI 操控（macOS）
```bash
# 1) 验证串口与蓝牙键鼠双通道
python agent/remote_cli.py status
python agent/remote_cli.py swipe up

# 2) 一键开启投屏小窗（三种方式任选，默认 SCREEN_SOURCE=window:auto 自动识别）
python agent/screen_window.py --mode quicktime                # USB 有线零安装（推荐，最稳还能顺便充电）
# python agent/screen_window.py --mode airplay --build-uxplay # 开源无线 AirPlay 投屏小窗（基于 UxPlay，任意 iPhone 无线投屏）
# python agent/screen_window.py --mode mirroring              # macOS 15+ 系统自带「iPhone 镜像」
python agent/screen.py --check

# 3) 配置你自己的视觉大模型 API Key（兼容 OpenAI / DeepSeek / 通义 / 豆包等）并运行
cp .env.example .env
# 编辑 .env 填入 OPENAI_API_KEY / OPENAI_BASE_URL / VLM_MODEL
python agent/phone_agent.py "回主屏打开备忘录，帮我看看最上面两条笔记标题是什么"
```

### 平台支持边界（如实说明）

| 功能模块 | macOS | Windows / Linux |
|---|---|---|
| 浏览器一键刷机 & 命令行 `agent/flash.py` | ✅ 完整支持 | ✅ 完整支持 |
| 蓝牙键鼠物理操控（`remote_cli.py` / `hw.py`） | ✅ 完整支持 | ✅ 完整支持 |
| 投屏小窗截屏（`screen_window.py` / `screen.py`）与本地 OCR（`ocr.py`） | ✅ 完整支持 | 🚧 当前仅支持 macOS（支持自接 `--screen-sock` 画面流，欢迎提交 Windows 适配 PR） |

---

## 合规与免责声明

本项目基于 **MIT 协议** 开源，仅限用于 **个人无障碍辅助、移动端 UI 自动化测试、个人内容检索与嵌入式 AI 交互研究**。  
严禁将本项目用于批量刷赞/刷评/养号、恶意爬虫或任何违反平台用户协议与法律法规的用途。使用者须自行承担合规责任。

---

## 需求反馈与社区共建

需要适配其他开发板、补充某款 iPhone 机型的屏幕标定、想要 Windows/Linux 投屏方案、新手势动作或新视觉模型接口？欢迎直接来提需求（中英文均可）：

- **💡 提交功能需求**：[点此新建功能需求 Issue](https://github.com/wenhanting/iphone-ble-agent/issues/new?template=feature_request.yml)
- **🔧 开发板与机型适配**：[点此提交硬件/标定适配需求](https://github.com/wenhanting/iphone-ble-agent/issues/new?template=hardware_support.yml)
- **🐛 刷机或运行报错**：[点此提交问题反馈](https://github.com/wenhanting/iphone-ble-agent/issues/new?template=bug_report.yml)
- **💬 交流与脑暴**：[前往 GitHub Discussions 讨论区](https://github.com/wenhanting/iphone-ble-agent/discussions)

---

## 作者与交流

**文瀚霆（Hanting Wen）** · 湖南炭圭合体科技有限公司（CS Fusion）创始人。  
*把做过的，蒸馏出来。*

- GitHub：[@wenhanting](https://github.com/wenhanting)
- X：[@HantingWen](https://x.com/HantingWen)
- 视频号：搜索「非技术老板的AI翻身路」
- 商务与开源联系邮箱：[whanting06@gmail.com](mailto:whanting06@gmail.com)
