# iPhone-BLE-Agent（中文指南）

**用一块 30 元的 ESP32-S3 开发板，给任意视觉大模型装上“物理蓝牙键鼠手”操控真实 iPhone。**

*免越狱 · 零手机外挂 · 苹果原生蓝牙复合键鼠（鼠标 + 物理键盘）· 微弧自然手势 · Set-of-Mark 视觉定位*

[English README](./README.md) · [**⚡ 浏览器 10 秒一键在线刷机**](https://wenhanting.github.io/iphone-ble-agent/)

---

## 为什么要做这个项目？

iPhone 对第三方触控注入封锁极严。相比越狱或不稳定软件方案，**iPhone-BLE-Agent** 100% 走苹果官方原生支持的 **蓝牙指针（辅助触控）+ 蓝牙物理键盘（BLE HID）** 协议：

```mermaid
flowchart LR
    VLM["任意视觉大模型<br/>(GPT / Claude / 通义 / DeepSeek)"] -->|JSON 动作指令| Agent["电脑端控制引擎<br/>Set-of-Mark 标尺网格 + 本地 OCR"]
    Phone["真实 iPhone<br/>(无需越狱/无插件)"] -->|QuickTime 有线 / 投屏小窗| Agent
    Agent -->|USB 串口 115200| ESP["ESP32-S3 (约¥30)<br/>v2 复合键鼠固件"]
    ESP -->|加密蓝牙 HID<br/>微弧非对称变速手势| Phone
```

### 核心特性

1. **单芯片蓝牙复合键鼠（Mouse + Keyboard）**：同时暴露鼠标（`Report ID 1`）与标准物理键盘（`Report ID 2`），既能点能划，也能 1 秒物理输入文字与快捷键。
2. **自然微弧运动引擎（`motion.h`）**：
   - **滑屏（`NDRAG`）**：非对称 Minimum-Jerk（最小急动度）变速曲线 + 二次贝塞尔大拇指微弧 + 随机毫秒微抖动，告别死板直线；
   - **精准点击（`TAP`）**：保持恒定线性步速，避免触发 iOS 指针非线性加速度跳档，全屏任意位置（含底栏输入框）误差 ≤ 10px。
3. **不污染电脑剪贴板的安全输字**：纯英文/拼音走 `TYPE` 物理敲键；macOS 下中文支持通过苹果「通用剪贴板」+ 蓝牙 `Cmd+V` 1 秒输入，并在粘贴完成后**自动还原你原本的 Mac 剪贴板**。
4. **跨 App 通用视觉操控**：本地自动叠画 OCR 编号框 + 100px 坐标标尺网格，无需为每个 App 写死坐标，接入任意 OpenAI 兼容视觉模型 API 即可用自然语言操控手机。
5. **高危操作人工刹车闸门**：遇到付款、输入密码/验证码、登录授权、删除或公开发布信息时自动暂停交由本人确认。
6. **零门槛浏览器在线刷机**：无需装 Arduino 或配置编译环境，打开网页 10 秒刷完。

---

## 30 元硬件选购避坑清单

| 物品 | 推荐型号 | 避坑提示 |
|---|---|---|
| 核心板 | **ESP32-S3-N16R8**（16MB Flash + 8MB OPI PSRAM，双 Type-C 口） | 淘宝/拼多多约 ¥28–35；务必认准带双 Type-C 口，刷机与日常控制插标 `COM` / `TTL` 的口 |
| 数据线 | 支持数据传输的 Type-C 线 | Mac 若用双头 C-to-C 线直插认不到串口，请换 **USB-A 转 C 数据线 + 转接头/扩展坞** |
| 手机 | 任意 iPhone（iOS 15+） | 需开启「设置 → 辅助功能 → 触控 → 辅助触控（小白点）」 |

---

## 3 分钟快速上手

### 第一步：浏览器 10 秒一键刷入固件
1. 将 ESP32-S3 的 `COM`/`TTL` 口插上电脑；
2. 用 **Chrome 或 Edge** 打开在线刷机台：[**https://wenhanting.github.io/iphone-ble-agent/**](https://wenhanting.github.io/iphone-ble-agent/)；
3. 点击 **「连接串口并一键刷入 v2.0 固件」**，选对应串口等待 10 秒完成；
4. 刷完后板载 RGB 灯会**蓝灯慢闪**（等待配对）。

### 第二步：iPhone 蓝牙配对与一键验机
1. iPhone 打开「设置 → 辅助功能 → 触控 → **辅助触控**」，确认「执行触摸手势」已打开，「跟踪灵敏度」调至约 **75%**；
2. iPhone 打开「设置 → 蓝牙」点击 **`iPhone-BLE-Agent`** 配对，板载灯变**绿灯常亮**；
3. **实体键防呆测试**：直接短按板子上的 `BOOT` 键，手机屏幕会立刻执行一次自然微弧上滑。

### 第三步：运行电脑端通用 AI 操控引擎
```bash
git clone https://github.com/wenhanting/iphone-ble-agent.git
cd iphone-ble-agent
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 1) 验证串口与蓝牙双通道
python agent/remote_cli.py status
python agent/remote_cli.py swipe up

# 2) 配置你自己的视觉大模型 API Key（兼容 OpenAI / DeepSeek / 通义 / 豆包等）
cp .env.example .env
# 编辑 .env 填入 OPENAI_API_KEY / OPENAI_BASE_URL / VLM_MODEL

# 3) Mac 连接手机画面（USB 插线打开 QuickTime -> 新建影片录制 -> 选你的 iPhone）
python agent/phone_agent.py "回主屏打开备忘录，帮我看看最上面两条笔记标题是什么"
```

---

## 合规与免责声明

本项目基于 **MIT 协议** 开源，仅限用于 **个人无障碍辅助、移动端 UI 自动化测试、个人内容检索与嵌入式 AI 交互研究**。  
严禁将本项目用于批量刷赞/刷评/养号、恶意爬虫或任何违反平台用户协议与法律法规的用途。使用者须自行承担合规责任。

---

## 作者与交流

**文瀚霆（Hanting Wen）** · 湖南炭圭合体科技有限公司（CS Fusion）创始人。  
*把做过的，蒸馏出来。*

- GitHub：[@wenhanting](https://github.com/wenhanting)
- X：[@HantingWen](https://x.com/HantingWen)
- 视频号：搜索「炭圭AI / 非技术老板的AI翻身」
- 商务与开源联系邮箱：[whanting06@gmail.com](mailto:whanting06@gmail.com)
