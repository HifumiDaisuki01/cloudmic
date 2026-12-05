# CloudMic Next · 云麦下一代

**CloudMic 内置 Kokoro 离线语音，并支持阿里云百炼、Azure Speech 和独立 HTTPS 中转。** 为言语障碍人士、需要文字发声的人，以及不方便开口的玩家提供更简单的交流方式。

手机打字，电脑发声，让游戏和聊天软件里的对方听见你。

[下载 Windows 版](https://github.com/HifumiDaisuki01/cloudmic/releases/latest) · [手机配对页](https://cm.keran.cc/) · [使用说明](使用说明.md) · [自行部署](部署教程.md)

![CloudMic Next Windows 桌面](https://github.com/HifumiDaisuki01/cloudmic/releases/download/v2.0.1/windows-smoke.png)

## 这是一次重建

2.0 重新设计了桌面客户端、手机网页、配对协议、语音队列和云端中转。**不是旧版换皮，也不兼容 1.x 的配对服务器。**

- **无需自备服务器**：手机网页与文字中转由独立 HTTPS 服务提供。
- **独立 Windows EXE**：无需安装 Python、Qt、Node.js 或 FFmpeg。没有 Electron / WebView；使用轻量桌面 UI，开发依赖已经随成品打包。
- **统一的新界面**：浅色桌面、清晰的音色与设备选择；手机适配窄屏与系统深色模式。
- **扫码或 8 位码配对**：电脑与手机身份分离；新设备配对 10 分钟过期，房间最长 24 小时。刷新配对会撤销旧连接。
- **明确的朗读状态**：电脑接收 → 排队 → 合成 → 播放 → 完成 / 失败，转发成功不再冒充朗读成功。
- **声音不打架**：有界队列、重复消息抑制、停止并清空、超过 30 秒的排队消息自动跳过。断线不自动重发旧文字。
- **自然语音与离线兜底**：Kokoro v1.1 INT8 和 Matcha 都可在电脑本机合成中英语音。还可选 Windows 本地语音、Edge TTS、自备密钥的阿里云百炼或 Azure Speech。
- **为延迟优化**：短句按句合成、内存音频缓存、独立网络与播放线程。界面显示电脑接收至开始播放的实际耗时。

## 立即使用

1. 从 Releases 下载 `CloudMic-3.0.2-windows-x64.zip`，解压后运行 `CloudMic.exe`。也可单独下载 EXE，许可证和使用说明在 ZIP 中更齐全。
2. 点“仅用扬声器试听”，确认当前音色正常。
3. 手机扫描电脑二维码，或打开配对页输入电脑上的 **8 位码**。
4. 输入文字或点击快捷短语，即可发声。手机与电脑可以在不同网络中。

### 让游戏听见声音

**2.0.1 已内置官方 VB-CABLE Pack45 完整包（1.29 MB），终端用户无需另外下载。**

1. 首次启动若没有 CABLE Input，自动解压并启动官方静默安装器，无需点击应用内安装确认。
2. Windows 若请求管理员权限，点一次“是”；已经以管理员身份运行时通常不再需要这一步。应用不绕过系统 UAC。
3. 安装后自动重新检测音频设备；设备可用时切到 CABLE Input 并关闭扬声器试听。驱动要求重启而设备尚未出现时，会提示重启，并避免本次开机期间反复安装。
4. 游戏或聊天软件的麦克风选 **CABLE Output**。按键说话、语音激活仍在游戏内设置。

已有 VB-CABLE 就跳过安装。取消管理员确认、安装失败或超时会显示结果，可点“安装虚拟麦 · VB-Audio”重试；不会自动重启电脑。

VB-CABLE 由 **VB-Audio / Vincent Burel** 提供，属于 **donationware，欢迎支持原作者**。[官网与捐助](https://vb-audio.com/Cable/) · [当前分发许可](https://vb-audio.com/Services/licensing.htm)。只包含标准 VB-CABLE，不包含 A+B / C+D；驱动保留原作者许可，不能按 CloudMic 的 MIT 许可重新授权。

Windows 内核驱动仍需管理员权限，受限云电脑若禁止安装，需联系环境提供者或使用已有设备。

## 语音与延迟

| 模式 | 特点 | 条件 |
|---|---|---|
| Kokoro v1.1 INT8（默认） | 本机 CPU 合成，中英混读和多种音色 | 模型随 Windows 版打包，无需 API 密钥 |
| Matcha（离线） | 独立的中英离线语音模型，有一个音色 | 随 Windows 版打包，无需 API 密钥 |
| 仅在线自然语音 | 在线失败时直接报告，不切换声音 | 网络可用 |
| 本地语音 | 不需要联网，响应通常更直接 | 音质和语言取决于 Windows 已安装的语音包 |
| 阿里云百炼 | Qwen-Audio 3.1 Flash / Plus、CosyVoice V3 Flash / V3 Plus / V2，以及千问 3 TTS Flash Realtime | 在设置中选地域、模型系列、模型和音色，填写百炼 API Key |
| Azure Speech | 官方接口，使用个人订阅 | 在设置中填写区域和密钥；费用由你的订阅承担 |

网络、模型合成、文字长度与音频设备都会影响延迟；本项目**不承诺固定毫秒数或所有网络下的可达性**。界面的 `ms` 是电脑接收文字至开始播放的时间，不包含手机到电脑的传输，也不证明对方已听见。

中转只传文字和状态。Kokoro 在电脑本机生成音频，手机配对仍需联网。

## 隐私与安全

- 配对全程 HTTPS/WSS，身份凭据在 WebSocket 首条认证消息中传输，不放在 URL 查询参数。
- 8 位码使用 32 字符字母表（40 bit），服务器保留碰撞检测；电脑与手机各自使用独立随机 256 bit 凭据。
- IP 级创建 / 配对限速、连接数限制、认证超时、单条最多 500 字。
- 房间凭据哈希和连接状态存于中转进程内存，服务重启后需重新配对。聊天正文只在转发时处理。
- Kokoro 和 Windows 本地模式在电脑上合成。选用 Edge TTS、Azure 或阿里云百炼时，文字发送给对应语音服务。
- 手机会话凭据放在 `sessionStorage`，快捷短语放在 `localStorage`；对话记录只保存在当前页面内存。
- 桌面偏好保存在 `%LOCALAPPDATA%\CloudMicNext\settings.json`。Azure 和百炼密钥使用 Windows 凭据管理器，不写入仓库或普通 JSON。
- 音频缓存只在进程内存；SAPI 的短暂 WAV 文件在合成后删除。关闭程序会清除内存缓存。

## 项目结构与开发

```text
relay/                  单进程 aiohttp 中转与手机网页
  server.py             房间、认证、限速与转发
  public/               HTML / CSS / JavaScript
  deploy/               宝塔独立站点与 systemd 配置
desktop/
  cloudmic/             UI、配置、传输、语音队列、音频输出
  main.py               Windows 启动入口
  requirements*.txt     固定的运行 / 构建依赖
  CloudMic.spec         独立 EXE 打包配置
tests/                  桌面队列与取消等回归测试
scripts/                中转集成检查与许可证收集
```

Windows 开发使用 Python 3.12，运行 `desktop/build.bat` 在本机打包，生成 `desktop/dist/CloudMic.exe`。GitHub Releases 提供已发布的二进制版本。运行测试：

```bash
python -m pip install -r desktop/requirements-dev.txt
python -m pytest -q
python -m pip install -r relay/requirements.txt
python relay/server.py --port 8787 --origin http://127.0.0.1:8787
# 另一个终端
python scripts/check_relay.py
```

完整部署和维护说明见 [部署教程](部署教程.md) 与 [修改说明](修改说明.md)。旧版实现可从 Git 历史及旧 Releases 获取；不会删除旧 release。

## 兼容与验证边界

目标平台为 Windows 10/11 x64。Windows Server、受限云桌面、蓝牙音频、游戏内按键说话和特定虚拟驱动需要在实际设备中验证。自动检查覆盖消息队列、取消、状态传递、配对认证、断线恢复，以及 Windows 打包程序启动，**不代替真人音质试听、虚拟麦克风端到端听音和国内网络测试**。具体范围见 [验证记录](docs/VALIDATION.md)。

MIT（应用与中转）；依赖保留各自许可，参见 [第三方声明](THIRD_PARTY_NOTICES.md)。反馈：FAQ@keran.cc。

© 2026 Keran Technology
