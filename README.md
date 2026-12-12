# iTEST Studio 2.0

> iTEST 云平台的自动作答工作台 —— .NET 8 + WPF 重写版，Python 引擎在后台跑。

![platform](https://img.shields.io/badge/platform-Windows-0ea5e9) ![stack](https://img.shields.io/badge/.NET-8-512bd4) ![stack](https://img.shields.io/badge/WPF-Yes-68217a) ![stack](https://img.shields.io/badge/Python-backend-f59e0b)

![iTEST Studio 主界面](docs/screenshots/01.png)

## 下载

成品包直接放在仓库 `dist/` 目录（不进 Git 历史，不用等 Release）：

```
https://github.com/XxxGBRCxxX/itest-helper/raw/main/dist/ItestStudio-2.0.2-win-x64.zip
```

[点此直接下载](https://github.com/XxxGBRCxxX/itest-helper/raw/main/dist/ItestStudio-2.0.2-win-x64.zip)（84,426,823 字节 / 80.5 MB，更新于 2026-12-09）—— 也可以在 GitHub 上打开 Release 页 **v2.0.2** 或仓库 dist/ 目录自己取。

```
SHA256  8c9aae894beaa3e299bb9bf660ea7f42a05fd1f68c8463a7e01630919dba4548
```

打不开 GitHub 时把上面的地址套一层镜像：`https://gh-proxy.com/` + 原地址（服务器直出，不经 GitHub）。

解压后双击 ItestStudio.exe（或 启动.bat）。第一次启动会自己装运行环境：没 Python 就自动下载安装，再建虚拟环境装依赖，进度写在日志里；机器上要有 .NET 8 桌面运行时。也可以先跑 install.bat 只装环境。

## 这版是什么

前几版是纯 Python + Tkinter 的单文件脚本，能干完活但界面粗糙、配置散落、跑起来一个黑框。这一版把**界面整个换成 .NET 8 + WPF**：左栏账号与模型配置，右栏试卷列表，底部一条操作带，最下面是实时日志 —— 全部在同一个窗口里，配置落 `config.yml`，API Key 用 Windows DPAPI 加密后存本机，不落明文。

底下的抓卷、答题、听力转写仍然是 Python 在跑（`backend/`），WPF 进程通过 `Services/AgentBridge.cs` 起一个 python 子进程、走 stdio 交换 JSON。**为什么不全部用 C# 重写**：转写要用 Vosk / faster-whisper 与 FFmpeg，这些在 Python 侧现成可用，重写一遍是纯浪费；界面才是真正需要重做的那部分。

## 架构

| 层 | 位置 | 做什么 |
|---|---|---|
| 界面 | `App.xaml` `MainWindow.xaml` `Services/*.cs` | 配置、试卷列表、进度、日志、DPAPI 加密 |
| 引擎 | `backend/*.py` | Selenium 驱动 Edge/Chrome 登录、分页抓卷、逐题作答、听力转写 |
| 驱动 | `edgedriver.exe`（自行下载） | 大版本必须与本机 Edge 一致 |
| 旧版 | `legacy/python-gui` `legacy/python-src` | 早期 Tkinter 版与更早的命令行版，留作对照 |

## 完整功能

### 1. 一键装运行环境

双击 exe 就自己找 Python：没有就静默装官方 3.12（装当前用户、勾 PATH），再建 backend\.venv 装依赖，阿里云源装不动自动换清华、pypi；启动时自动查一次，缺什么补什么，日志里能看到第几个包。

### 2. 登录与读卷

走统一认证填账号密码登录，再分页拉取试卷列表，区分模拟练习与正式考试，需要考试码的当场弹框问六位码。

### 3. 听力整段转写

页面内注入 MediaRecorder 录完整段音频，faster-whisper 优先、Vosk 保底，一次转写供整道大题复用。

### 4. 模型只出答案

页面探针先收题号、题型与选项文本，大模型只回题号到答案的映射，CSS 选择器一律由程序生成。

### 5. 九类题型覆盖

单选、多选、填空、阅读简答、翻译、作文、完形、改错与十五选十各有专门写法，多选靠点 label 绕开受控组件。

### 6. 逐页核对与补答

每页填完按答题卡强制核对，缺题跳回补齐，最多四轮；仍有缺口就写诊断文件并停下，不硬提交。

### 7. 本地答案缓存

同一页文本哈希加题号命中本地缓存文件，重复试卷不再重复调用模型，既省额度也省等待时间。

### 8. 双前端共用后端

Tkinter 轻量版与深色 WPF 版 Studio 共用同一套 Python 后端，界面与浏览器操作走标准输入输出的 JSON 行协议。

### 9. 密钥本机加密

API Key 用 Windows DPAPI 加密后存到用户目录，配置文件里不留明文，换机即失效。

### 10. 界面与配置

账号、浏览器（Edge / Chrome / 无头）、模型接口与 Key、是否自动交卷都在一个窗口里改，改完即存；API Key 用 DPAPI 按当前 Windows 账户加密，换账户读不出来。

## 截图

| 主界面 | 运行日志 |
|---|---|
| ![主界面](docs/screenshots/01.png) | ![日志](docs/screenshots/02.png) |

第二张是点「刷新列表」之后的真实状态：底部日志打出「刷新列表失败：还没登录」，状态栏同步变成「刷新列表失败」。**失败就说失败**，不糊一个假的成功提示。

## 运行

**1. 装运行环境（自动）**

下载 zip 解压后直接双击 `ItestStudio.exe`：第一次启动会自己找 Python，没有就静默装官方 3.12（装当前用户、勾 PATH），再建 `backend\.venv` 装依赖，阿里云源装不动自动换清华、pypi，进度写在窗口日志里。也可以先跑 `install.bat`（等价于 `ItestStudio.exe --setup`）只装环境；窗口底栏还有个「装依赖」按钮，环境坏了点它就地重装。

**2. 准备驱动**

从 [Microsoft Edge WebDriver](https://developer.microsoft.com/microsoft-edge/tools/webdriver/) 下载与本机 Edge 大版本一致的 `msedgedriver.exe`，改名 `edgedriver.exe` 放到仓库根。

**3. 构建并启动**

```
dotnet build ItestStudio.csproj -c Release
bin\Release\net8.0-windows\ItestStudio.exe
```

**4. 首次配置**

填学号 / 密码、选浏览器、填 OpenAI 兼容接口（默认 `https://api.deepseek.com/v1` + `deepseek-chat`）与 API Key，点「登录」。

## 目录结构

```
App.xaml(.cs)          应用入口与主题
MainWindow.xaml(.cs)   主窗口
Services/AgentBridge.cs  WPF ↔ Python 子进程的 stdio 协议
Services/AppConfig.cs    config.yml 读写
Services/SecureKey.cs    DPAPI 加解密
Themes/Modern.xaml       深色主题
backend/                 Python 引擎（agent / ai / audio / core / dom / selen）
legacy/python-gui/       早期 Tkinter 版
docs/screenshots/        界面截图
```

## 与 Python 版的关系

`legacy/` 里是旧版，能跑但不再维护：`python-gui` 是 Tkinter 单窗口版，`python-src` 是最早的命令行版（衍生自下面的参考项目）。新版在功能上覆盖旧版的全部能力，区别在界面、配置持久化与日志可读性。

## 参考项目

- [YDHusky/itest](https://github.com/YDHusky/itest) — 新版算法参照的原始项目
- [DeepSeek 开放平台默认 Base URL](https://api.deepseek.com/v1)
- [Microsoft Edge WebDriver 下载](https://msedgedriver.microsoft.com/)
- [Pollsp/itest_ChongChong](https://github.com/Pollsp/itest_ChongChong) — iTEST 提交报文与题库结构参考
- [1752370874-blip/itest-english-assistant](https://github.com/1752370874-blip/itest-english-assistant) — iTEST 英语题型处理思路参考
- [senzhk/ADBKeyBoard](https://github.com/senzhk/ADBKeyBoard) — 通过 adb 广播向输入框注入文本的思路参考

最初的试卷结构、登录流程与题型判定是在该项目的思路上跑通的，之后按实机流量重写了驱动层与作答流程。感谢原作者。

## 引用的资源与接口

- [object Object]
- [object Object]
- [object Object]

## 关于 Vibe Coding

典型的 Vibe Coding 迭代产物：先把上游脚本在本机跑通，再让模型按真实报错一条条加兜底，答题卡核对、答案缓存、日志剥 ANSI 都是踩坑后补的。

> 开发方式是 Vibe Coding：人定流程与验收标准、盯着真实报错改，AI 承担具体代码与排查。这一版从 Tkinter 迁到 WPF 的过程中，界面骨架、DPAPI 封装、stdio 协议都是让模型先写、人再按实机行为一条条纠。

## 更新日志

### 2.0.2 · 修复版（2026-12-08）

- 装环境不再死循环：依赖清单砍到 7 个真需要的包，删掉没人 import 的 SpeechRecognition（Python 3.13 上它会拖进 standard-aifc→standard-chunk，装到第 52 个包必挂）、pydub、pyyaml
- 不再卡在 PEP 517 隔离构建：先装 setuptools/wheel，再用 --no-build-isolation 装依赖，只有源码包的 srt 也几秒编完；本机实测 198 秒装完 45 个包（原来十几分钟不动）
- 每个源 20 分钟超时、真错误当场上屏；失败记到 setup-fail.txt，10 分钟内不再自动重装，点「装依赖」可以强制再来一次
- 配置保存不再崩：整段 try、先写临时文件再换名；密码用 DPAPI 存 password.bin，settings.json 里不留明文
- 新增「保存配置」按钮，关窗也会自动保存；支持 ITEST_HOME 指定配置目录
- 界面自报版本改成从程序集读，2.0.2 不再和发布号对不上

### 2.0.0 · 修复版（2026-12-08）

- 启动时自己装运行环境：没有 Python 就静默装官方 3.12（装当前用户、勾 PATH），再建 backend 目录下的 .venv 装齐依赖，阿里云源装不动自动换清华、再换 pypi，日志里能看到装到第几个包
- 修好依赖探测：以前 importlib.util 没导入，一探就抛异常，于是装了也说没装；现在真去 import 关键包，缺哪个报哪个
- install.bat 收成一行 ItestStudio.exe --setup，装完提示「以后启动会自动检查」
- 机器上缺 .NET 8 桌面运行时时给可点的下载指引，不再直接闪退
- 界面与引擎同一套 exe：WPF 走 JSON 行协议起 Python 子进程，界面挂了还能命令行跑

### 2.0.0（2026-12-06）

- 界面用 .NET 8 + WPF 整个重写：左栏账号与模型、右栏试卷列表、底部操作带与实时日志
- 九类题型各有写法，多选靠点 label 绕开受控组件；每页按答题卡强制核对，缺题跳回补齐
- 听力录完整段再转写，faster-whisper 优先、Vosk 保底，一次转写供整道大题复用
- 同一页文本哈希加题号命中本地缓存，重复试卷不再重复调模型
- API Key 用 Windows DPAPI 加密后存用户目录，配置文件里不留明文

## 现状与已知不足

GUI 与 Studio 2.0 都能从登录跑到交卷，题型覆盖九类；不足是不支持口语录音、附件上传与拖拽匹配，听力识别率一般，且仓库内没有可引用截图。

这一版（Studio 2.0）已能登录、读卷与作答；**截图取自真机运行**，图中日志为本机实录。

## 交流

QQ 群：**1131347924**

<img src="assets/qq-group.png" width="240" alt="QQ 群二维码">

## 声明

- 本项目为个人学习与自用工具，代码仅供交流参考，请自行评估在你所在环境中的合规性。
- 仓库内不含任何真实账号、密码、API Key 或题库数据；`config.yml` 由程序在运行时写在本机，首次启动时字段为空。
- iTEST 云平台、Unipus 及相关商标归各自所有者，本项目与其无任何关联。


<!-- kit:limits:begin -->

## 已知限制

- 仅 Windows：依赖 Edge WebDriver，大版本必须与本机 Edge 一致。
- 答案由模型生成，交卷前需要人工过一遍；低置信度题会单独标出来。
- iTEST 前端改版后需要更新页面选择器。

<!-- kit:limits:end -->

<!-- kit:footer -->

---

## 许可证

本仓库以 **MIT** 许可发布，见 [LICENSE](LICENSE)。转载、二次开发请保留版权声明。

## 反馈

- 问题与建议：本仓库 Issues
- 交流群：QQ 群 **1131347924**（[一键加群](https://qm.qq.com/q/6AIIn87Luo)）