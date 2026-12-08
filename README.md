# iTEST 自动答题

> 把 iTEST 试卷读下来，逐页让模型填回去

![platform](https://img.shields.io/badge/platform-Windows-0ea5e9) ![stack](https://img.shields.io/badge/stack-Python-94a3b8) ![stack](https://img.shields.io/badge/stack-Tkinter-94a3b8) ![stack](https://img.shields.io/badge/stack-C%23%20WPF-94a3b8) ![stack](https://img.shields.io/badge/stack-.NET-94a3b8)

![iTEST 自动答题](docs/screenshots/01.png)

## 简介

iTEST Studio 2.0 是 iTEST 云平台的自动作答工具：界面负责学号登录、读卷选卷与交卷，Python 后端用 Selenium 接管浏览器，逐页读题、剥掉答题卡与倒计时后交给大模型，只要一份「题号到答案」的对应关系，填法由程序自己生成；听力先整段录音再转写，每页按答题卡核对，缺题最多补问 4 轮，答案在本地缓存。另附两套旧实现。

**要点**

- 界面与分析逻辑彻底分离，后端只走标准输入输出，界面崩了也能命令行跑
- 停止键在下一个安全检查点生效，不会把填一半的卷子直接提交
- 模型看不到图片题就如实报题号，不静默跳过也不硬编一个答案
- 踩坑写回 README：驱动版本、临时目录、tab 崩溃与 eager 加载

## 功能（共 31 项）

### 登录（4）

- **学号密码登录** — 在 SSO 登录页填学号与密码并提交，随后每秒轮询一次是否跳回 iTEST，最多等 25 秒；超时或落回登录页都判失败，日志里写明是哪种。
- **浏览器与无头模式** — 可选 Edge 或 Chrome，勾「无头模式」时以 1280×900 的 new headless 跑；驱动版本与本机浏览器不匹配会把旧驱动改名并给出官方下载地址。
- **接口 Key 加密保存** — 模型 Key 用 Windows DPAPI 以当前用户身份加密，落在用户配置目录的 api-key.bin 文件里，换 Windows 用户或换机器都解不开。
- **模型通道配置** — 可填任意 OpenAI 兼容的 Base URL、模型名与 Key，默认 api.deepseek.com 与 deepseek-chat；Key 空着也能登录，作答前补上。

### 读卷（3）

- **读练习与考试列表** — 登录后先读练习页与考试页：练习从 train 页的表格行解析，考试走 exam/list 接口按 10 条一页翻，最多翻 20 页。
- **列表信息与刷新** — 每份试卷显示类型（练习或考试）、名称、上次得分与是否需要考试码；可随时点「刷新列表」重新拉取，不必重新登录。
- **进入试卷** — 选中后按类型分流：练习走 doMockTest 带 ppId，考试先取考试校验串再用 judgeEntry 拿入口地址；两处都追加 skipEnvTest 跳过环境检测。

### 答题（9）

- **逐页遍历** — 用各页 pageNumber 之和与 ITest.Answer.curPageNumber 算出总页数，从第 1 页走到第 N 页；翻页先调 gotoPage，失败再点答题卡。
- **页面探针收题** — 在页面里按 qid 分组读可见区块，取题型 single、multiple、dropdown、write 与题号、选项文字，模型只看这份结构化数据。
- **文本净化** — 发模型前先剥掉 script、style、答题卡、倒计时与姓名学号区，并删掉 mm:ss 形式的剩余时间，免得模型把倒计时当题干。
- **模型作答与解析** — 按 JSON 模式请求，temperature 0.2，失败重试 3 次；回包按题号与 qid 对齐，多余键丢弃，缺的题留给核对阶段再问。
- **本地答案缓存** — 同一页文本取前 4000 字做 SHA1 再拼题号当键，命中就直接复用上次答案；重跑同一份卷不会重复花钱。
- **选择题填写** — 单选、多选一律点 label 而不是 input（Vue 只认 label 的点击），多选逐个点，点完回读选中态确认没被清掉。
- **填空与简答** — 填空、阅读简答、翻译、作文按控件类型分别写：输入框与文本域用原生 setter 再派发 input 事件，富文本编辑区直接改 innerText。
- **完形填空与改错** — 完形填空写 select 并同步隐藏域 selIntVal；改错题既写 value 属性也写当前值，少写一处网站就认定未作答。
- **15 选 10 题型** — 按 qsubindex 把答案映射成选项字母逐个点选，选项顺序以页面实际渲染顺序为准，不按题面标的字母。

### 听力（4）

- **整段录音** — 页面里检测到 audio 或 video 才注入 MediaRecorder 整段录制，时长夹在 4 秒到 15 分钟之间；没有音频的题直接跳过，不空转。
- **音频转码** — 录到的 webm 或 mp4 交给随包的 ffmpeg 转成 16kHz 单声道 wav，转码失败就报错，不拿空文本冒充听不清。
- **转写双通道** — 优先 faster-whisper 的 small.en 模型（CPU int8、开 VAD），装不上再回落 model 目录里的 vosk 英文模型，两个都没有就明确报错。
- **转写结果复用** — 同一段音频只转写一次并按音频键缓存，交给模型的文本截到 4000 字，整卷多题共用一段录音时不重复识别。

### 核对与交卷（6）

- **答题卡核对** — 每页填完读答题卡里题号项的勾选类名强制核对，把没勾上的题号收集起来，作为补答依据。
- **缺题补答** — 缺题时跳回对应页只重问缺的那几道，最多 4 轮；仍有缺口就写 diagnostics 下的未完成 JSON 并停下，不静默交卷。
- **交卷前等待** — 填完先等设定秒数（默认 8 秒）再动提交按钮，留出人工复核时间；等待时长在设置里改，改成 0 就是立即提交。
- **手动交卷二次确认** — 点「提交试卷」先弹确认框问是否现在交卷、并提醒交卷后答案就定稿，确认后点提交按钮再点确认层，两步都做完才算发出。
- **自动交卷开关** — 勾「答题完成后自动交卷」就把等待与提交接在作答流程尾部；默认不勾，避免一场还没核对完的卷子被交掉。
- **停止与中断** — 「停止」给后端发 stop 与 close，2.5 秒内没退出就杀掉整个后端进程树，界面回到可重新登录的状态。

### 界面与配置（3）

- **进度与日志** — 状态行按 goto、read、fill、done 四个阶段更新，进度条跟着走；日志按级别上色只留最近 600 行，可一键清空。
- **后端进程桥接** — 启动时向上找 backend 虚拟环境里的 python，找不到就用系统 python；配置以临时 JSON 交给后端，子进程 TEMP 统一指到项目内临时目录。
- **崩溃与诊断** — 后端异常退出会把退出码写进日志并落到用户配置目录的 crash.log；第三方库的 ANSI 颜色码与调试行在显示前被剥掉。

### 旧实现对照（2）

- **旧 Tkinter 界面版** — gui 目录是上一代界面：保存配置、登录并读取试卷、刷新列表、开始答题、单独提交当前试卷、停止，进考试时弹框要六位考试码。
- **最早的命令行版** — src 目录是最早的脚本版：改 config.yml 里的账号、模型地址与等待秒数后跑 main.py，功能与新版同源但没有界面与核对。

## 截图

<details>
<summary>展开全部 2 张</summary>

![截图 2](docs/screenshots/02.png)

</details>

## 技术栈

`Python` `Tkinter` `C# WPF` `.NET` `Selenium` `Vosk` `faster-whisper`

## 直接下载

本仓库自带可运行成品：

```
https://github.com/XxxGBRCxxX/itest-helper/raw/main/dist/ItestStudio-2.0.0-win-x64.zip
```

[点此直接下载](https://github.com/XxxGBRCxxX/itest-helper/raw/main/dist/ItestStudio-2.0.0-win-x64.zip)（84,420,309 字节 / 80.5 MB）—— 也可以到仓库 dist/ 目录自己取。

```
SHA256  55378862accd6ab26a1d4758e0ac18cdd447256354ec156bb4a95af4013c9ea4
```

更新于 2026-12-08（文件在仓库里最后一次变化的时间）。

打不开 GitHub 时把下载地址套一层镜像：`https://gh-proxy.com/` + 原地址（服务器直出）。

解压后双击 ItestStudio.exe（或 启动.bat）。第一次启动会自己装运行环境：没 Python 就自动下载安装，再建虚拟环境装依赖，进度写在日志里；机器上要有 .NET 8 桌面运行时。也可以先跑 install.bat 只装环境。

## 更新日志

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

## 快速开始

**环境**

Windows + .NET 8 SDK + Python 3.10+ + Edge WebDriver（大版本需与本机 Edge 一致）。

**构建**

```
dotnet build ItestStudio.csproj -c Release
bin\Release\net8.0-windows\ItestStudio.exe
```

**后端依赖**

```
cd backend && pip install -r requirements.txt
```

**旧版**

早期 Tkinter 版与命令行版在 `legacy/`，能跑但不再维护。

## 参考项目

本项目在设计与实现过程中参考了以下开源项目与技术资料：

- [YDHusky/itest](https://github.com/YDHusky/itest) — 新版算法参照的原始项目
- [DeepSeek 开放平台默认 Base URL](https://api.deepseek.com/v1)
- [Microsoft Edge WebDriver 下载](https://msedgedriver.microsoft.com/)
- [Pollsp/itest_ChongChong](https://github.com/Pollsp/itest_ChongChong) — iTEST 提交报文与题库结构参考
- [1752370874-blip/itest-english-assistant](https://github.com/1752370874-blip/itest-english-assistant) — iTEST 英语题型处理思路参考
- [senzhk/ADBKeyBoard](https://github.com/senzhk/ADBKeyBoard) — 通过 adb 广播向输入框注入文本的思路参考

感谢原作者的公开工作。

## 引用的资源与接口

- [DeepSeek 平台用量与 Key 管理](https://platform.deepseek.com/usage)
- [阿里云 PyPI 镜像（install.bat 使用）](https://mirrors.aliyun.com/pypi/simple)
- [iTEST 平台入口（Unipus）](https://itestcloud.unipus.cn)

## 关于 Vibe Coding

典型的 Vibe Coding 迭代产物：先把上游脚本在本机跑通，再让模型按真实报错一条条加兜底，答题卡核对、答案缓存、日志剥 ANSI 都是踩坑后补的。

> 本项目的开发方式属于 Vibe Coding：由人确定方向、结构与验收标准，AI 承担大量具体编码与排查，人负责逐项核对、跑通、改口径。代码按"能跑通、说得清"的标准交付，不假装是流水线工程。

## 现状与已知不足

GUI 与 Studio 2.0 都能从登录跑到交卷，题型覆盖九类；不足是不支持口语录音、附件上传与拖拽匹配，听力识别率一般，且仓库内没有可引用截图。

## 交流

QQ 群：**1131347924**

<img src="assets/qq-group.png" width="240" alt="QQ 群二维码">

## 声明

- 本项目为个人学习与自用工具，代码仅供交流参考，请自行评估在你所在环境中的合规性。
- 仓库内不含任何真实账号、密钥、题库或他人隐私数据；示例配置中的凭据均为占位符。
- 与项目无关的第三方平台、商标、接口归各自所有者。
