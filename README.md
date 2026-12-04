# PolyStrata Manager v1.3.3

**Project creation / 项目创作声明：** This project was created by ChatGPT. / 本项目由 ChatGPT 完成。

[简体中文](#简体中文) | [English](#english)

## 简体中文

PolyStrata Manager 是一个用于 Windows 的本地 PolyStrata 安装管理工具，提供模型服务启动管理、上下文长度设置、运行窗口控制，以及通过 ZIP 包进行的手动更新。

### 主要功能
- 自定义上下文长度，支持 `K`、`M` 和 `Tokens`；无单位数字沿用旧规则，按 K Tokens 解释。
- 手动显示或隐藏运行窗口；隐藏时从任务栏移除，不会自动隐藏。
- 手动选择 GitHub Releases Source code ZIP 或 main 分支 ZIP 进行更新。
- 更新前检查 ZIP 结构、版本标记、可读取的更新说明，并计算 SHA-256。
- GitHub Release / Commit 查询为可选操作；网络不可用或查询超时不会阻止本地 ZIP 检查。
- 在同级新目录准备更新，并调用 PolyStrata 官方 `START-HERE.bat --update`；失败时保留旧安装。
- 检查 ZIP 路径穿越、符号链接、重复路径、Windows 特殊路径、文件数量和解压大小。

### 更新与离线限制
ZIP 检查、SHA-256 计算、版本识别和解压准备可以离线完成。但 PolyStrata 官方更新程序仍可能需要联网下载或更新引擎及 Python 依赖，因此完全离线时官方更新步骤可能失败。失败时管理器应保留旧安装，不切换到未完成的新目录。

GitHub 元数据查询不能证明用户手动选择的 ZIP 与某个 Commit 完全一致。本工具不声称对 ZIP 完成数字签名验证；运行更新前应由用户确认 ZIP 来源可信。

### 使用要求
- Windows 10 / 11
- Python 3.10 或更新版本，且安装 Tkinter

解压安装包后，双击 `Launch_Manager.bat` 启动。

### 项目声明
本项目由 ChatGPT 完成。项目代码、说明和更新行为仍应由使用者在实际环境中审查和测试。PolyStrata 是其各自权利人的项目名称；本管理器并非 PolyStrata 官方产品。

## English

PolyStrata Manager is a Windows utility for managing a local PolyStrata installation. It provides model-service launch management, context-length settings, runtime-window controls, and manual ZIP-based updates.

### Features
- Custom context length using `K`, `M`, or `Tokens`; unitless numbers retain the legacy interpretation of K tokens.
- Manually show or hide the runtime window. Hiding removes it from the taskbar; the window is not hidden automatically.
- Manually select a GitHub Releases source ZIP or a ZIP snapshot of the main branch for updates.
- Inspect ZIP structure, version markers and available release notes, and calculate SHA-256 before updating.
- GitHub Release / Commit lookup is optional. Network failures and timeouts do not block local ZIP inspection.
- Stage updates in a new sibling directory and invoke the official PolyStrata `START-HERE.bat --update`; retain the old installation if the update fails.
- Check ZIP archives for path traversal, symlinks, duplicate paths, Windows-special path components, excessive entry counts and expanded sizes.

### Update and offline limitations
ZIP inspection, SHA-256 calculation, version detection and extraction preparation can be performed offline. The official PolyStrata updater may still need network access to download or update the engine and Python dependencies. If those steps fail, the manager is intended to keep the old installation and not switch to the incomplete new directory.

GitHub metadata lookup does not prove that a manually selected ZIP exactly matches a particular commit. This tool does not claim to perform digital-signature verification. Users must confirm that they trust the selected ZIP before running its update scripts.

### Requirements and launch
- Windows 10 / 11
- Python 3.10 or later with Tkinter

Extract the package and double-click `Launch_Manager.bat`.

### Project statement
This project was created by ChatGPT. Users should review the code and test update behavior in their own environments. PolyStrata is the project name of its respective rights holders; this manager is not an official PolyStrata product.
