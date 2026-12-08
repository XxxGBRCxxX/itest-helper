# iTEST 自动答题 · GUI 版

基于 [YDHusky/itest](https://github.com/YDHusky/itest) 改造成的桌面图形界面版：
不用改代码、不用命令行，填账号 → 点登录 → 选试卷 → 点开始。

## 一、直接使用（推荐）

1. 解压 `ITestGUI-YYYYMMDD.zip` 到任意目录（路径别带中文空格也行，但浅一点更稳）。
2. 双击 `ITestGUI\ITestGUI.exe`。
3. 填写：
   - **用户名 / 密码**：iTEST（Unipus）账号
   - **Base URL / 模型 / API Key**：任意 OpenAI 兼容接口，默认 `https://api.deepseek.com/v1` + `deepseek-chat`
   - **浏览器**：默认 `edge`（Windows 自带）；也可选 chrome / firefox
   - **提交前等待(秒)**：答案填完后等多久再点提交，默认 10 秒，留着让你自己核对
4. 点「登录并读取试卷」→ 列表出现「模拟练习」和「正式考试」两类。
5. 选中一张 → 点「开始答题」（或双击）。勾了「答完自动提交」就会在等待后自动交卷；
   不勾则只填不交，你在浏览器里自己检查后点「单独提交当前试卷」。

## 二、工作流程（和原版一致）

```
登录 sso.unipus.cn
  → 拉试卷列表（模拟练习 / 正式考试）
  → 进入试卷（需要考试码的会弹框问你要）
  → 抓听力资源 mp3 → ffmpeg 转 wav → vosk 本地识别成英文文本
  → 整页题干 HTML + 听力文本 发给大模型，拿回每题答案
  → 逐题填写（选择/输入/写作），跨页自动翻页
  → 等待 N 秒 → 提交
```

## 三、从源码运行

```bat
install.bat     :: 建 .venv 并装依赖（阿里云镜像）
start.bat       :: 打开界面
```

## 四、自己打包 exe

```bat
build.bat       :: PyInstaller（build.spec）→ dist\ITestGUI\ → dist\ITestGUI-YYYYMMDD.zip
```

产物结构：

```
dist\ITestGUI\
  ITestGUI.exe
  model\            vosk 英文模型（68 MB）
  lib\ffmpeg.exe    音频转码
  edgedriver.exe    浏览器驱动（装了 Edge 就用它）
  _internal\        PyInstaller 运行时
```

## 五、目录说明

| 文件 | 作用 |
| --- | --- |
| `gui.py` | Tkinter 界面：配置、试卷列表、日志、按钮 |
| `itest_core.py` | 核心流程（登录/进卷/抓音频/问 AI/填答案/提交），所有步骤可中断 |
| `ai_bridge.py` | 调 OpenAI 兼容接口，返回 `{"ans":[...]}` |
| `audio_conv.py` | mp3→wav（pydub+ffmpeg）、wav→文本（vosk） |
| `itest_orig.py` | 原版 itest.py，留作对照 |
| `config.yml` | 界面保存的配置（首次运行自动生成） |
| `build.spec` / `build.bat` / `tools/make_zip.py` | 打包 |

## 六、已知限制

- **考试码**：部分正式考试需要六位码，程序会弹框要，填错就进不去。
- **听力识别**：vosk 小模型英文识别率一般，嘈杂音频会拖累正确率；想更准可以在 `ai_bridge.py` 里把听力文本也交给模型纠错。
- **反作弊**：iTEST 有切屏检测/摄像头监考时，自动化操作会被记录；界面版不做任何伪装。
- **答案质量**：取决于所选模型；模型只拿到 HTML 与听力文本，看不到图片题里的图。
- **首次启动慢**：要先解压 68 MB 模型目录、初始化浏览器，十几秒属正常。
