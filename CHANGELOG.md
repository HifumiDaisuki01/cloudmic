# Changelog

## 3.0.1

- 配对界面保留申请房间、WebSocket 和身份校验的错误说明。直连失败且检测到系统代理时，尝试通过代理连接。
- 新增 Matcha 中英离线语音。主界面显示正在使用的引擎，并可仅用扬声器试听当前音色。

## 3.0.0

- 百炼新增 Qwen-Audio 3.1 Flash 和 Plus。设置页可按地域、系列、模型和音色选择。
- 移除 GitHub Actions 自动构建与发布流程。Windows 可以在本地通过 `desktop/build.bat` 打包。

## 2.2.0

- 新增阿里云百炼，支持多种 CosyVoice 和千问实时语音合成模型，音色按模型自动筛选。
- 百炼与 Azure 的 API Key 单独保存在 Windows 凭据管理器。

## 2.1.0

- Windows 桌面端默认使用随包提供的 Kokoro v1.1 INT8 本地语音。
- 手机配对迁移到独立中转 `https://cm.keran.cc`。升级后需要重新配对。

## 2.0.1 — 内置虚拟麦克风

完整官方 VB-CABLE Pack45 内置在 EXE；首次缺少设备时自动静默安装，保留系统 UAC。安装后刷新设备并自动选择，待重启标记避免重复安装，支持取消/失败后重试。根据当前官网许可保留 VB-Audio 来源、donationware 说明与捐助入口。

## 2.0.0 — CloudMic Next

完全重置的下一代。重建轻量桌面端、手机网页、Workers / SQLite Durable Objects 中转、配对认证、消息状态和语音队列。

移除旧版 Qt 单文件客户端、自备 Python 中转部署要求、内置云服务凭据机制与集成驱动安装。1.x 的代码和发布记录保留在 Git 历史及旧 Releases。

本版本针对 Windows 10/11 x64。自动测试不代替真实音质、虚拟麦克风和网络验收；详情见 README。
