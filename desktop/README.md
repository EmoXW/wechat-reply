# AIChat · macOS App

SwiftUI 原生管理器，最低 macOS 14，Apple Silicon。图标直接使用项目的 `panel/ui/wechat-reply.png`。

## 使用

[下载 AIChat 1.1.3（Apple Silicon DMG）](https://github.com/EmoXW/wechat-reply/releases/download/desktop-v1.1.3/AIChat-1.1.3-arm64.dmg) · [发布记录及 SHA256 校验文件](https://github.com/EmoXW/wechat-reply/releases/tag/desktop-v1.1.3)

把 DMG 中的「AIChat」拖到「应用程序」，双击打开。在运行概览中点击「一键启动」，进入「管理面板」扫码登录助手微信，再到「私聊中转」选择一个管理员并全局开启。无需逐个选择好友。文字中转不需要配置 AI API Key。

App 内置 Python 和 uv.lock 锁定的 Python 依赖、agent-wechat 4.11.0 原生组件，不依赖系统 Python、Node 或 Docker。语音/视频等扩展能力可能还需要系统中的 ffmpeg、yt-dlp；AI 功能需要模型密钥。

- 三个服务由 App 作为子进程管理。关闭主窗口后从 Dock 隐藏，仅保留菜单栏；从菜单栏显示控制台时恢复 Dock 图标，退出 App 会停止它启动的服务。
- App 不会接管或停止其他安装的服务；专用本机端口为 18766（面板）和 18774（微信接入）。
- 数据保存在 `~/Library/Application Support/AIChat`。App 更新不会覆盖配置、登录态或聊天记录。
- 默认不自动启动服务、不注册登录项；可以在偏好设置中开启。
- 不读取源码工作区的密钥或聊天记录。`WECHAT_DESKTOP_DATA` 可为测试指定隔离的数据目录。
- 这是本地 ad-hoc 签名构建，没有 Apple Developer ID 签名和公证。分发到其他 Mac 可能需要在系统安全设置中允许打开。

## 自定义模型供应商

在内嵌管理面板的「系统设定 → 模型与密钥 → 添加供应商」填写显示名称、唯一标识、Chat Completions / Responses 协议、接口根地址和可选 API Key。保存后在模型用途中选择供应商，点击「选择模型」获取列表、搜索并直接选用，也可继续手动填写模型 ID。供应商页面提供获取与刷新入口；列表使用短期缓存，连接或凭据改变后自动失效，不提供兼容列表的服务会明确提示。自定义供应商支持编辑和删除，正在使用的供应商会阻止删除；凭据单独保存，删除供应商时保留。

## 验证

`python3 desktop/smoke_test.py` 在临时目录中验证随 App 分发的 Python 依赖、微信组件版本、管理面板和中转设置保存，不登录真实账号。

## 构建

需要 Apple Silicon Mac、Xcode command line tools、Python 3.11+ 和 uv。Python 应使用可重定位的 python-build-standalone 发行版（例如 uv 管理的 Python），构建时完整复制该运行环境。

```bash
mkdir -p desktop/build/cache
uv export --frozen --no-dev --no-emit-project --no-hashes --no-header \
  --output-file desktop/build/cache/requirements.txt
uv pip install --python /path/to/standalone/python3 \
  --target desktop/build/dependencies -r desktop/build/cache/requirements.txt
```

从 npm registry 获取 `@agent-wechat/cli@4.11.0` 的 tarball，校验其 registry integrity 后解包到 `desktop/build/cache/package`；根据包内 `native-release.json` 下载 `wx-v4.11.0-darwin-arm64` 到 `desktop/build/cache/wx-native`。`build.py` 再次核对原生二进制的固定 SHA-256（`def6bb4d…7f3243`）。构建不下载或使用账户信息。

```bash
python3 -m pip install ds-store mac-alias
/path/to/standalone/python3 desktop/build.py --dmg
```

构建结果在 `dist/AIChat.app` 和 `dist/AIChat-1.1.3-arm64.dmg`。`--skip-compile` 复用已有 Swift 二进制，`--dmg-only` 仅生成镜像。构建产物、下载缓存和运行环境均被 git 忽略。

App 资源中包含 Python 项目源文件、管理器 Swift 源码、构建脚本及许可文本。修改后请重新打包；内置 App 不会自动从上游更新，以保留本 fork 的私聊中转功能。

会话配置底部可查看和切换监听状态；停止监听后仍可在原处重新开启，机器人回复开关保持原样。全局中转接收的私聊会明确注明由全局开关控制。

「AI回复」只展示已添加的会话。移除仅暂停该会话的 AI 功能，重新添加会恢复配置。「私聊中转」自动收录私聊，支持逐个暂停，双方共用聊天记录。全局切换等待当前私聊回复完成，群聊不受影响。
