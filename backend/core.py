"""iTEST 作答引擎（重构版）。

相对旧版（YDHusky/itest）的算法改动：
1. 以网站分页模型为准：各 section 的 pageNumber 之和 = 总页数，ITest.Answer.curPageNumber = 当前页，
   按 1..N 逐页走，不再依赖「下一题」按钮碰运气。
2. 探测 → 作答 → 写回三段分离：先用页面里真实存在的控件生成题目清单（qid/题型/选项），
   再把「题号 → 答案」交给模型，最后按清单写控件。模型不再生成 CSS 选择器（旧版最大败笔：
   选择器写错就静默填不上，最后交白卷）。
3. 答题卡强制核对：每轮结束检查 #datika 的 xn 状态，没记录的题跳回去补答，最多 4 轮；
   仍有缺口就写 diagnostics 并明确停下，不假装成功。
4. 听力整段录制：页面内注入 MediaRecorder 抓整段音频，一次转写、整个大题复用。
5. 文本脱敏：发给模型前剔除姓名/学号段与倒计时数字。
6. 所有阻塞点支持中断；失败一律抛异常给上层。
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import datetime
from typing import Callable, Dict, List, Optional

from dom import (
    JS_COLLECT_QUESTIONS,
    JS_FILL_ANSWERS,
    JS_GOTO_PAGE,
    JS_PAGE_MODEL,
    JS_RECORD_AUDIO,
    JS_SANITIZE_TEXT,
    JS_VERIFY_CARD,
)

BASE = 'https://itestcloud.unipus.cn/utest/itest'

DEFAULTS = {
    'login_url': 'https://sso.unipus.cn/sso/login?service=https%3A%2F%2Fitestcloud.unipus.cn%2Futest%2Fitest%2Flogin',
    'exam_list_url': f'{BASE}/s/exam',
    'exam_api': f'{BASE}-mobile-api/student/exam/list',
    'exam_entry_api': f'{BASE}/s/clsanswer/judgeEntry',
    'exam_token_api': f'{BASE}-mobile-api/student/exam/examToken',
    'mock_list_url': f'{BASE}/s/train',
    'mock_data_url': f'{BASE}/s/jcxl/mock',
    'mock_do_url': f'{BASE}/s/jcxl/mock/doMockTest',
    'driver_type': 'edge',
    'headless': False,
    'model': 'deepseek-chat',
    'base_url': 'https://api.deepseek.com/v1',
    'max_repair_rounds': 4,
}


class Stopped(Exception):
    pass


class AgentError(Exception):
    pass


class Agent:
    """一个 iTEST 账号的作答会话。UI 通过 emit 回调收事件。"""

    def __init__(self, emit: Callable[[dict], None], config: dict, stop_flag=None):
        self.emit_cb = emit
        self.cfg = {**DEFAULTS, **(config or {})}
        self.stop_flag = stop_flag
        self.session = None
        self.ai = None
        self.transcriber = None
        self.papers: List[dict] = []
        self.paper: Optional[dict] = None
        self.transcript: Dict[str, str] = {}
        self.page_of: Dict[str, int] = {}     # 题号 -> 页码（补答时用）
        self.cache: Dict[str, str] = {}       # 「页码文本哈希|题号」-> 答案，避免同一套卷子重复问模型
        self._load_cache()

    # ------------------------------------------------------------ 基础设施

    def emit(self, kind: str, **payload):
        self.emit_cb({'event': kind, **payload})

    def log(self, msg: str, level: str = 'info'):
        self.emit('log', msg=msg, level=level)

    def progress(self, page: int, total: int, phase: str, **kw):
        self.emit('progress', page=page, total=total, phase=phase, **kw)

    def check_stop(self):
        if self.stop_flag is not None and self.stop_flag.is_set():
            raise Stopped()

    def sleep(self, seconds: float):
        end = time.time() + max(0.0, seconds)
        while time.time() < end:
            self.check_stop()
            time.sleep(0.15)

    def js(self, script: str, *args):
        return self.session.driver.execute_script(script, *args)

    # ------------------------------------------------------------ 答案缓存

    def _cache_file(self) -> str:
        base = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data')
        os.makedirs(base, exist_ok=True)
        return os.path.join(base, 'answers-cache.json')

    def _load_cache(self):
        try:
            with open(self._cache_file(), 'r', encoding='utf-8') as fh:
                self.cache = json.load(fh)
        except Exception:  # noqa: BLE001
            self.cache = {}

    def _save_cache(self):
        try:
            with open(self._cache_file(), 'w', encoding='utf-8') as fh:
                json.dump(self.cache, fh, ensure_ascii=False)
        except Exception as exc:  # noqa: BLE001
            self.log(f'答案缓存写入失败：{exc}', 'warning')

    # ------------------------------------------------------------ 浏览器 / 登录

    def open(self):
        if self.session is not None:
            return
        from selen import make_session
        self.log(f"启动 {self.cfg['driver_type']} 浏览器…")
        self.session = make_session(self.cfg['driver_type'], bool(self.cfg['headless']), self.log)
        try:
            driver = getattr(self.session, 'driver', None)
            if driver is not None:
                driver.set_page_load_timeout(60)
                driver.set_script_timeout(60)
        except Exception:  # noqa: BLE001
            pass
        from ai import AiClient
        if self.cfg.get('api_key'):
            self.ai = AiClient(self.cfg['api_key'], self.cfg['model'], self.cfg['base_url'])
        else:
            self.ai = None
        from audio import Transcriber
        self.transcriber = Transcriber(self.log)
        self.log('浏览器就绪', 'success')

    def require_ai(self):
        if self.ai is not None:
            return self.ai
        if not self.cfg.get('api_key'):
            raise AgentError('还没填模型 API Key：登录和列试卷不需要它，开始作答案前要补上')
        from ai import AiClient
        self.ai = AiClient(self.cfg['api_key'], self.cfg['model'], self.cfg['base_url'])
        return self.ai

    def login(self, username: str, password: str, driver_type: str = 'edge', headless: bool = False):
        self.cfg['username'] = username
        self.cfg['password'] = password
        self.cfg['driver_type'] = driver_type
        self.cfg['headless'] = headless
        self.open()
        if not username or not password:
            raise AgentError('账号或密码为空')
        self.log('打开登录页…')
        try:
            self.session.selenium_get(self.cfg['login_url'])
        except Exception as exc:  # noqa: BLE001
            self.log(f'登录页没在超时内加载完（{type(exc).__name__}），继续尝试填表', 'warning')
        self.sleep(1.2)
        self.session.send_key("input[name='username']", username)
        self.session.send_key("input[name='password']", password)
        self.session.try_click(".help-block input[type='checkbox']", max_attempt=1, timeout=4)
        self.session.try_click('#login', max_attempt=2, timeout=10)
        for _ in range(25):
            self.check_stop()
            self.sleep(1.0)
            url = self.session.get_current_url() or ''
            if 'itestcloud.unipus.cn' in url and '/login' not in url:
                self.log('登录成功', 'success')
                return {'ok': True, 'url': url}
        raise AgentError('登录没跳回 iTEST：检查账号密码、验证码，或首次登录需要人工处理')

    # ------------------------------------------------------------ 列表

    def list_papers(self) -> List[dict]:
        if self.session is None:
            raise AgentError('还没登录：先在左边填账号密码，点「登录」')
        self.open()
        out: List[dict] = []
        try:
            out += self._list_mocks()
        except Exception as exc:  # noqa: BLE001
            self.log(f'模拟练习列表读取失败：{exc}', 'warning')
        try:
            out += self._list_exams()
        except Exception as exc:  # noqa: BLE001
            self.log(f'正式考试列表读取失败：{exc}', 'warning')
        self.papers = out
        self.log(f'共 {len(out)} 份可作答试卷')
        return out

    def _list_mocks(self) -> List[dict]:
        from parsel import Selector
        self.session.selenium_get(self.cfg['mock_list_url'])
        self.sleep(1.0)
        res = self.session.get(self.cfg['mock_data_url'])
        sel = Selector(text=res.text)
        out = []
        for tr in sel.css('table tbody tr'):
            tds = [(td.css('::text').extract_first() or '').strip() for td in tr.css('td')]
            if len(tds) < 5:
                continue
            out.append({'kind': 'mock', 'id': tds[1], 'name': tds[2] or tds[1],
                        'times': tds[3], 'score': tds[4], 'need_code': False})
        return out

    def _list_exams(self) -> List[dict]:
        self.session.selenium_get(self.cfg['exam_list_url'])
        self.sleep(1.0)
        out, page = [], 1
        while page <= 20:
            self.check_stop()
            res = self.session.post(self.cfg['exam_api'], json={'curPage': page, 'pageSize': 10})
            body = res.json() or {}
            if body.get('msg') != 'SUCCESS':
                break
            rs = body.get('rs') or {}
            for item in rs.get('data') or []:
                out.append({
                    'kind': 'exam',
                    'id': str(item.get('ksdId', '')),
                    'name': item.get('examName') or item.get('name') or str(item.get('ksdId', '')),
                    'times': '',
                    'score': '',
                    'need_code': bool(item.get('examCodeFlag')),
                })
            if page >= int(rs.get('totalPage') or 1):
                break
            page += 1
        return out

    # ------------------------------------------------------------ 进入试卷

    def enter(self, index: int, kind: str = 'auto', code: str = ''):
        self.open()
        if not self.papers:
            self.list_papers()
        paper = None
        if kind in ('mock', 'exam'):
            pool = [p for p in self.papers if p['kind'] == kind]
            paper = pool[index] if 0 <= index < len(pool) else None
        elif 0 <= index < len(self.papers):
            paper = self.papers[index]
        if paper is None:
            raise AgentError('选中的试卷不在列表里，请刷新列表')
        self.paper = paper
        self.log(f"进入《{paper['name']}》（{paper['kind']}）…")

        if paper['kind'] == 'mock':
            url = f"{self.cfg['mock_do_url']}?ppId={paper['id']}&returnUrl={self.cfg['mock_list_url']}"
            self.session.selenium_get(url)
            token = self._token_from_url()
            self.session.try_click('.layui-layer-btn0', max_attempt=1, timeout=6)
            if not token:
                raise AgentError('没拿到试卷 token（模拟练习入口变了？）')
        else:
            res = self.session.post(self.cfg['exam_entry_api'],
                                    data={'examId': paper['id'], 'examCode': code or ''})
            data = (res.json() or {}).get('data') or {}
            if not data.get('url'):
                raise AgentError('进不去这场考试：考试码错误或还没到开放时间')
            self.session.selenium_get(data['url'] + f"&returnUrl={self.cfg['exam_list_url']}")
            token = data.get('token', '')
        self.session.headers.update({'token': token})
        res = self.session.post(self.cfg['exam_token_api'], data={})
        url = ((res.json() or {}).get('rs') or {}).get('url') or ''
        if not url:
            raise AgentError('试卷地址换取失败')
        self.session.selenium_get(url + '&skipEnvTest=true')
        self.session.try_click('.layui-layer-btn0', max_attempt=1, timeout=4)
        self.session.try_click('#success-ok', max_attempt=1, timeout=4)
        self.sleep(3)
        model = self.js(JS_PAGE_MODEL)
        if int(model.get('totalPages') or 0) <= 0:
            raise AgentError('试卷页打开了但没识别到分页，可能还在环境检测页')
        self.log(f"试卷已打开：{model['totalPages']} 页", 'success')
        return {'ok': True, 'pages': int(model['totalPages']), 'name': paper['name']}

    def _token_from_url(self) -> str:
        from urllib.parse import parse_qs, urlparse
        cur = self.session.get_current_url() or ''
        return (parse_qs(urlparse(cur).query).get('token') or [''])[0]

    # ------------------------------------------------------------ 主流程

    def run(self, auto_submit: bool = False, wait_seconds: int = 8):
        self.check_stop()
        model = self.js(JS_PAGE_MODEL)
        total = int(model.get('totalPages') or 0)
        if total <= 0:
            raise AgentError('没识别到分页信息，先点「进入试卷」')

        self.page_of.clear()
        for page in range(1, total + 1):
            self.check_stop()
            self.progress(page, total, 'goto')
            self.js(JS_GOTO_PAGE, page)
            self.sleep(0.9)
            questions = self.js(JS_COLLECT_QUESTIONS) or []
            if not questions:
                self.log(f'第 {page} 页没识别到题目，跳过', 'warning')
                continue
            for q in questions:
                self.page_of[str(q.get('num'))] = page
            self.progress(page, total, 'read', count=len(questions))
            self._maybe_transcribe(page)
            text = self._page_text()
            keybase = hashlib.sha1(text[:4000].encode('utf-8')).hexdigest()[:16]

            answers, pending = [], []
            for q in questions:
                hit = self.cache.get(f"{keybase}|{q.get('num')}")
                if hit:
                    answers.append({'num': q.get('num'), 'qid': q.get('qid'),
                                    'qtype': q.get('qtype'), 'answer': hit})
                else:
                    pending.append(q)
            if pending:
                got = self.require_ai().solve_page(text, pending, self.transcript, page)
                for a in got:
                    if a.get('answer') not in (None, ''):
                        self.cache[f"{keybase}|{a.get('num')}"] = a['answer']
                answers += got
                self._save_cache()
            if not answers:
                self.log(f'第 {page} 页模型没给答案，留给核对阶段补答', 'warning')
                continue
            if len(pending) < len(questions):
                self.log(f'第 {page} 页有 {len(questions) - len(pending)} 题命中本地答案缓存')
            self.progress(page, total, 'fill')
            res = self.js(JS_FILL_ANSWERS, answers) or {}
            self.log(f"第 {page} 页：模型给 {len(answers)} 个答案，写入 {res.get('written', 0)} 处"
                     + (f"，{len(res.get('missed') or [])} 处控件没找到" if res.get('missed') else ''),
                     'warning' if res.get('missed') else 'info')

        unanswered = self._verify_and_repair(total)
        self.progress(total, total, 'done')

        if unanswered:
            path = self._write_diagnostics(unanswered)
            raise AgentError('以下题号没被网站记录答案：'
                             + '、'.join(f"{u['num']}(p{u['page']})" for u in unanswered[:20])
                             + (f'；诊断：{path}' if path else ''))
        self.log('答题卡核对通过：每题都有记录', 'success')
        if auto_submit:
            return self.submit(wait_seconds)
        self.log('作答完成，未自动交卷。核对后点「提交」', 'success')
        return {'ok': True, 'pages': total, 'submitted': False}

    def _verify_and_repair(self, total: int) -> List[dict]:
        rounds = int(self.cfg.get('max_repair_rounds') or 4)
        missing: List[dict] = []
        for rnd in range(1, rounds + 1):
            self.check_stop()
            card = self.js(JS_VERIFY_CARD) or {}
            missing = card.get('missing') or []
            if not missing:
                return []
            if card.get('total') == 0:
                self.log('页面没有答题卡，跳过核对', 'warning')
                return []
            self.log(f'第 {rnd} 轮核对：{len(missing)} 题没有记录，逐个补答', 'warning')
            fixed = 0
            for item in missing:
                self.check_stop()
                num = str(item.get('num'))
                page = int(item.get('page') or self.page_of.get(num) or 0)
                if page <= 0:
                    page = self._find_page_of(num, total)
                if page <= 0:
                    continue
                self.js(JS_GOTO_PAGE, page)
                self.sleep(0.7)
                qs = self.js(JS_COLLECT_QUESTIONS) or []
                target = next((q for q in qs if str(q.get('num')) == num), None)
                if not target:
                    continue
                ans = self.require_ai().solve_page(self._page_text(), [target], self.transcript, page)
                if not ans:
                    continue
                res = self.js(JS_FILL_ANSWERS, ans) or {}
                if res.get('written'):
                    fixed += 1
                    self.log(f'第 {num} 题补答（p{page}）', 'info')
            if fixed == 0:
                break
        return [{'num': str(m.get('num')), 'page': int(m.get('page') or self.page_of.get(str(m.get('num')), 0))}
                for m in missing]

    def _find_page_of(self, num: str, total: int) -> int:
        """答题卡没给页码时，按页翻找。"""
        for page in range(1, total + 1):
            self.check_stop()
            self.js(JS_GOTO_PAGE, page)
            self.sleep(0.5)
            qs = self.js(JS_COLLECT_QUESTIONS) or []
            if any(str(q.get('num')) == num for q in qs):
                self.page_of[num] = page
                return page
        return 0

    # ------------------------------------------------------------ 文本 / 听力

    def _page_text(self) -> str:
        return (self.js(JS_SANITIZE_TEXT) or '').strip()

    def _maybe_transcribe(self, page: int):
        """只在页面上真有音频时录，避免每页都白录。"""
        has = self.js("() => !!document.querySelector('audio, video')") or False
        if not has:
            return
        key = f'page{page}'
        if key in self.transcript:
            return
        self.log(f'第 {page} 页有听力音频，整段录制中（别切走页面）…')
        payload = self.js(JS_RECORD_AUDIO)
        if not payload or not payload.get('audio'):
            self.log('这段音频录不到（可能是直播流），听力题只能靠上下文', 'warning')
            return
        text = self.transcriber.transcribe(payload['audio'], payload.get('mime', 'audio/webm'))
        self.transcript[key] = text
        self.log(f'第 {page} 页听力转写完成：{len(text)} 字符', 'success')

    # ------------------------------------------------------------ 提交 / 诊断

    def submit(self, wait_seconds: int = 8):
        self.open()
        self.log(f'{wait_seconds} 秒后提交…')
        self.sleep(wait_seconds)
        self.session.try_click('#submit-answer', max_attempt=2, timeout=5)
        self.session.try_click('.layui-layer-btn0', max_attempt=2, timeout=5)
        self.sleep(3)
        self.log('已点提交，请在浏览器里确认结果页', 'success')
        return {'ok': True, 'submitted': True}

    def _write_diagnostics(self, unanswered: List[dict]) -> str:
        try:
            base = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'diagnostics')
            os.makedirs(base, exist_ok=True)
            path = os.path.join(base, f"未完成-{datetime.now():%Y%m%d-%H%M%S}.json")
            with open(path, 'w', encoding='utf-8') as fh:
                json.dump({
                    'time': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                    'paper': (self.paper or {}).get('name', ''),
                    'unanswered': unanswered,
                }, fh, ensure_ascii=False, indent=2)
            self.log(f'诊断写入 {path}', 'warning')
            return path
        except Exception as exc:  # noqa: BLE001
            self.log(f'诊断写入失败：{exc}', 'warning')
            return ''

    def close(self):
        try:
            if self.session is not None and getattr(self.session, 'driver', None):
                self.session.driver.quit()
        except Exception:  # noqa: BLE001
            pass
        self.session = None
