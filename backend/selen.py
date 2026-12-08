"""浏览器会话：用 husky_spider_utils.SeleniumSession 起 Edge/Chrome。

两个必须遵守的细节（踩过）：
1. 它内部会执行 `self.driver_path += os.path.join(self.driver_path, "edgedriver.exe")`，
   所以只能传 './'，并且把工作目录钉在驱动所在目录；
2. 驱动版本必须与浏览器大版本一致，否则 SessionNotCreatedException。
   这里在失败时把旧驱动改名备份，提示去下对应版本。
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DRIVER = ROOT / 'edgedriver.exe'


class DriverError(RuntimeError):
    pass


def _prep_env():
    """驱动要建临时目录：%TEMP% 在受限进程里可能不可写，统一钉到 backend/.tmp。"""
    tmp = ROOT / 'backend' / '.tmp'
    tmp.mkdir(parents=True, exist_ok=True)
    os.environ['TEMP'] = str(tmp)
    os.environ['TMP'] = str(tmp)
    return tmp


def make_session(driver_type: str, headless: bool, log):
    tmp = _prep_env()
    try:
        from husky_spider_utils import SeleniumSession
    except ImportError as exc:  # pragma: no cover
        raise DriverError('缺少依赖 husky_spider_utils，请先运行 install.bat') from exc

    os.chdir(ROOT)  # 驱动在项目根
    if driver_type.lower().startswith('edge') and not DRIVER.exists():
        raise DriverError(f'找不到浏览器驱动：{DRIVER}')

    option = None
    try:
        from selenium.webdriver import ChromeOptions, EdgeOptions
        cls = EdgeOptions if driver_type.lower().startswith('edge') else ChromeOptions
        option = cls()
        option.add_argument('--start-maximized')
        option.add_argument('--mute-audio')
        option.add_argument('--disable-features=msEdgeSidebarV2')
        option.add_argument('--no-first-run')
        option.add_argument('--no-default-browser-check')
        # 受限环境（沙箱 / 精简系统）里 Edge 的渲染进程沙箱起不来，表现就是
        # "tab crashed"；这两个开关是 Chromium 官方给容器用的写法，正常机器上无副作用。
        option.add_argument('--no-sandbox')
        option.add_argument('--disable-dev-shm-usage')
        # 用户目录放在项目里：驱动默认往 %TEMP% 建，受沙箱/权限影响会报
        # cannot create temp dir for user data dir
        option.add_argument('--user-data-dir=' + str(tmp / 'profile'))
        # 页面资源（第三方统计等）经常拖很久，按 DOM 就绪即返回
        option.page_load_strategy = 'eager'
        if headless:
            option.add_argument('--headless=new')
            option.add_argument('--window-size=1280,900')
            option.add_argument('--disable-gpu')
    except Exception:  # noqa: BLE001
        option = None

    try:
        return SeleniumSession(
            driver_type=driver_type,
            driver_path='./',
            headers={},
            option=option,
        )
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)
        if 'only supports' in msg or 'SessionNotCreated' in msg:
            backup = DRIVER.with_suffix('.bak.exe')
            try:
                if backup.exists():
                    backup.unlink()
                DRIVER.rename(backup)
            except OSError:
                pass
            log('浏览器驱动版本与 Edge 不一致，已把旧驱动改名备份。'
                '请到 https://msedgedriver.microsoft.com/<你的Edge版本>/edgedriver_win64.zip 下载同名驱动放到项目根。')
        raise DriverError(msg) from exc
