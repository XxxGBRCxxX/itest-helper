"""iTEST 自动答题核心（基于 YDHusky/itest 改造）。

相对原版的改动：
1. 所有阻塞点（登录、AI 生成、逐题填写、翻页）都接受 `stop_event`，可随时中止；
2. `input("请输入六位考试码:")` 换成回调 `ask_code()`，GUI 里弹输入框；
3. 日志走 loguru，GUI 侧加 sink 就能实时看到；
4. 补了登录后的等待与页面就绪判断（原版登录完立刻发请求，容易抢跑）。
"""
import json
import os
import shutil
import tempfile
import time
from urllib.parse import urlparse, parse_qs

from loguru import logger
try:
    from husky_spider_utils import SeleniumSession
except ImportError:  # pragma: no cover - 给没装依赖的人一句人话
    raise SystemExit('缺少依赖 husky_spider_utils，请先运行 install.bat')



BASE_SSO = ("https://sso.unipus.cn/sso/login?service=https%3A%2F%2Fitestcloud.unipus.cn"
            "%2Futest%2Fitest%2Flogin%3F_rp%3D%252Fitest%253Fx%253D1742213323268")
EXAM_LIST_API = "https://itestcloud.unipus.cn/utest/itest-mobile-api/student/exam/list"
MOCK_PAGE = "https://itestcloud.unipus.cn/utest/itest/s/jcxl/mock"
EXAM_PAGE = "https://itestcloud.unipus.cn/utest/itest/s/exam"


class Stopped(Exception):
    """用户点了停止。"""


class ITestCore:
    def __init__(self, username, password, api_key, model="deepseek-chat",
                 base_url="https://api.deepseek.com/v1", driver_type="edge",
                 stop_event=None, ask_code=None, log=None, driver_path=''):
        self.username = username
        self.password = password
        self.api_key = api_key
        self.model = model
        self.base_url = base_url
        self.driver_type = driver_type
        self.stop_event = stop_event
        self.ask_code = ask_code or (lambda: "")
        self._log = log or logger.info
        self.driver_path = driver_path

        self.session = None
        self.ai_client = None
        self.current_ans = None
        self.current_kind = None

    # ---------------------------------------------------------------- 基础

    def say(self, msg, level='info'):
        getattr(logger, level, logger.info)(msg)

    def check_stop(self):
        if self.stop_event is not None and self.stop_event.is_set():
            raise Stopped()

    def open_session(self):
        from ai_bridge import ItestKimi
        self.say(f'启动浏览器（{self.driver_type}）…')
        # 注意：husky_spider_utils 把 driver_path 又拼回了自己（driver_path + driver_path + 驱动名），
        # 传目录会变成不存在的路径，只能传 './' 并把工作目录钉在驱动所在目录。
        try:
            self.session = SeleniumSession(BASE_SSO, driver_type=self.driver_type,
                                           driver_path='./')
        except Exception as exc:
            # 多半是浏览器自动更新后自带驱动版本对不上：把旧驱动挪开，让它自己下匹配版本
            self.say(f'自带驱动起不来（{type(exc).__name__}），改用自动下载的驱动重试…', 'warning')
            self.session = self._retry_with_auto_driver()
        self.ai_client = ItestKimi(api_key=self.api_key, model=self.model, base_url=self.base_url)

    def _retry_with_auto_driver(self):
        name = {'edge': 'edgedriver.exe', 'chrome': 'chromedriver.exe',
                'firefox': 'geckodriver.exe'}.get(self.driver_type, 'edgedriver.exe')
        local = os.path.join(os.getcwd(), name)
        backup = local + '.bak'
        moved = False
        if os.path.exists(local):
            os.replace(local, backup)
            moved = True
        try:
            return SeleniumSession(BASE_SSO, driver_type=self.driver_type, driver_path='./')
        finally:
            if moved and not os.path.exists(local):
                os.replace(backup, local)
            elif moved and os.path.exists(backup):
                os.remove(backup)

    def login(self):
        if self.session is None:
            self.open_session()
        self.say('正在登录 iTEST…')
        self.session.send_key("input[name='username']", self.username)
        self.session.send_key("input[name='password']", self.password)
        self.session.click(".help-block input[type='checkbox']")
        self.session.click("#login")
        time.sleep(6)
        self.check_stop()
        self.say('登录完成（如果窗口里还停在登录页，多半是账号密码或验证码）', 'success')

    # ---------------------------------------------------------------- 列表

    def get_exams(self):
        """正式考试列表。"""
        self.check_stop()
        self.session.selenium_get(EXAM_PAGE)
        exams = []

        def fetch(page):
            payload = {"curPage": page, "pageSize": 5}
            res = self.session.post(EXAM_LIST_API, json=payload)
            js = res.json()
            if js.get('msg') != 'SUCCESS':
                return 0, []
            return js['rs']['totalPage'], js['rs']['data']

        total, data = fetch(1)
        exams.extend(data)
        for p in range(2, (total or 1) + 1):
            self.check_stop()
            _, more = fetch(p)
            exams.extend(more)
        return exams

    def get_mocks(self):
        """模拟练习列表（表格页面直接解析）。"""
        self.check_stop()
        self.session.selenium_get("https://itestcloud.unipus.cn/utest/itest/s/train")
        res = self.session.get(MOCK_PAGE)
        from parsel import Selector
        html = Selector(text=res.text)
        out = []
        for tr in html.css(".paper-table tbody tr"):
            tds = tr.css("td")
            def txt(el):
                return (el.css("::text").extract_first() or '').strip()
            out.append({
                'id': txt(tds[0]) if len(tds) > 0 else '',
                'mock_id': txt(tds[1]) if len(tds) > 1 else '',
                'name': txt(tds[2]) if len(tds) > 2 else '',
                'times': txt(tds[3]) if len(tds) > 3 else '',
                'score': txt(tds[4]) if len(tds) > 4 else '',
            })
        return out

    # ---------------------------------------------------------------- 进入试卷

    def enter_mock(self, mock_info):
        self.check_stop()
        mock_id = mock_info['mock_id']
        url = (f"https://itestcloud.unipus.cn/utest/itest/s/jcxl/mock/doMockTest?ppId={mock_id}"
               f"&returnUrl=https://itestcloud.unipus.cn/utest/itest/s/jcxl/mock")
        self.say(f'进入模拟练习：{mock_info.get("name", mock_id)}')
        self.session.selenium_get(url)
        current = self.session.get_current_url()
        token = parse_qs(urlparse(current).query).get('token', [None])[0]
        self.session.try_click(".layui-layer-btn0", max_attempt=1, timeout=5)
        self.open_exam_page(token, 'https://itestcloud.unipus.cn/utest/itest/s/jcxl/mock&skipEnvTest=true')
        self.current_kind = 'mock'

    def enter_exam(self, exam_info):
        self.check_stop()
        payload = {"examId": exam_info['ksdId'], "examCode": ""}
        if exam_info.get('examCodeFlag'):
            code = self.ask_code()
            if not code:
                raise Stopped()
            payload['examCode'] = code
        self.say(f'进入考试：{exam_info.get("examName") or exam_info.get("name") or exam_info["ksdId"]}')
        res = self.session.post(
            "https://itestcloud.unipus.cn/utest/itest/s/clsanswer/judgeEntry", data=payload)
        data = res.json()['data']
        url = data['url'] + "&returnUrl=https://itestcloud.unipus.cn/utest/itest/s/exam"
        self.session.selenium_get(url)
        self.session.try_click(".layui-layer-btn0", max_attempt=1, timeout=5)
        self.open_exam_page(data['token'],
                            'https://itestcloud.unipus.cn/utest/itest/s/exam&skipEnvTest=true')
        self.current_kind = 'exam'

    def open_exam_page(self, token, return_url):
        self.check_stop()
        self.session.headers.update({"token": token})
        res = self.session.post(
            "https://itestcloud.unipus.cn/utest/itest-mobile-api/student/exam/examToken", data={})
        url = res.json()["rs"]["url"] + f"&returnUrl={return_url}"
        self.session.selenium_get(url)
        self.session.try_click(".layui-layer-btn0", max_attempt=1, timeout=3)
        self.session.try_click("#success-ok", max_attempt=1, timeout=3)
        time.sleep(3)
        self.say('试卷已打开', 'success')

    # ---------------------------------------------------------------- 听力 + AI

    def download_audio(self):
        self.check_stop()
        sections = self.session.get_element_selector("#main-content .itest-section")
        raw = sections.css(".itest-hear-reslist::text").getall()
        hear = []
        for item in raw:
            try:
                hear.extend(json.loads(item))
            except (json.JSONDecodeError, TypeError):
                continue
        if os.path.exists("hear_temp"):
            shutil.rmtree("hear_temp")
        os.makedirs("hear_temp", exist_ok=True)
        for i, url in enumerate(hear):
            self.check_stop()
            if isinstance(url, str) and url.startswith('http'):
                res = self.session.get(url, is_refresh=False)
                with open(f"./hear_temp/hear{i}.mp3", "wb") as fh:
                    fh.write(res.content)
        self.say(f'听力资源：{len(hear)} 个')

    def audio_to_text(self):
        self.check_stop()
        from audio_conv import mp3_to_wav, wav_to_str
        self.say('转码 mp3 → wav…')
        mp3_to_wav()
        self.check_stop()
        self.say('本地语音识别（vosk, en）…')
        text = wav_to_str()
        self.say(f'听力文本 {len(text)} 字符', 'success')
        return text

    def ask_ai(self):
        self.check_stop()
        self.download_audio()
        hear_text = self.audio_to_text()
        sections = self.session.get_element_selector("#main-content .itest-section").getall()
        question = "".join(sections)
        self.say(f'把试卷（{len(question)} 字符 HTML）发给模型 {self.model}…')
        ans = self.ai_client.write(question, hear_text)['ans']
        self.say(f'模型返回 {len(ans)} 道题的答案', 'success')
        return ans

    # ---------------------------------------------------------------- 填写

    def fill(self, ans):
        self.check_stop()
        self.current_ans = ans
        total = len(ans)
        for i, item in enumerate(ans):
            self.check_stop()
            qid = item.get('qid')
            qtype = item.get('type')
            css = item.get('css')
            value = item.get('ans')
            self.say(f'[{i + 1}/{total}] {qid} ({qtype}): {value}')
            if qtype == 'write':
                self.session.send_key(css, value)
                if i != total - 1:
                    self.next_page()
            elif qtype in ('select', 'input'):
                if qtype == 'select':
                    self.session.try_click(css, max_attempt=1, timeout=5)
                else:
                    self.session.send_key(css, value)
                if i != total - 1:
                    nxt = ans[i + 1]
                    if nxt.get('type') != 'write':
                        if nxt.get('qsubindex') == '1':
                            self.next_page()
                    else:
                        self.next_page()
        self.say('所有题目已填写', 'success')

    def next_page(self):
        self.session.try_click("#footer .goto a", max_attempt=1, timeout=3)

    def submit(self, sleep_time=10):
        self.check_stop()
        self.say(f'{sleep_time} 秒后提交…')
        time.sleep(max(0, sleep_time))
        self.session.try_click("#submit-answer", max_attempt=1, timeout=3)
        self.session.try_click(".layui-layer-btn0", max_attempt=1, timeout=3)
        time.sleep(5)
        self.say('已提交', 'success')

    def close(self):
        try:
            if self.session is not None and getattr(self.session, 'driver', None):
                self.session.driver.quit()
        except Exception:
            pass
