"""iTEST 自动答题 · GUI 版（Tkinter，无额外 UI 依赖）。

界面分四块：
  1. 账号与 AI 配置（保存到 config.yml）
  2. 试卷列表（模拟练习 + 正式考试）
  3. 操作按钮（登录 / 刷新 / 开始 / 停止 / 提交）
  4. 实时日志

所有网络与浏览器操作都在后台线程里跑，界面不会卡；点「停止」会在下一个安全检查点退出。
"""
import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk

import yaml
from loguru import logger

APP_TITLE = 'iTEST 自动答题'
CONFIG_NAME = 'config.yml'
DEFAULT_CONFIG = {
    'username': '',
    'password': '',
    'ai': {
        'base_url': 'https://api.deepseek.com/v1',
        'model': 'deepseek-chat',
        'apikey': '',
    },
    'driver_type': 'edge',
    'sleep_time': 10,
}


def resource_dir():
    """只读资源（model / lib / edgedriver）所在目录：打包后是 _internal，源码运行是脚本目录。"""
    if getattr(sys, 'frozen', False):
        return getattr(sys, '_MEIPASS', app_dir())
    return app_dir()


def app_dir():
    """打包成 exe 后取 exe 所在目录，源码运行时取脚本目录。"""
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


class LogSink:
    """把 loguru 的输出塞进队列，Tk 主线程再取出来写控件。"""

    def __init__(self, q):
        self.q = q

    def write(self, message):
        self.q.put(message)


class App:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry('980x760')
        self.root.minsize(860, 640)

        self.cfg = self.load_config()
        self.log_queue = queue.Queue()
        self.rows = []
        self.core = None
        self.worker = None
        self.stop_event = threading.Event()

        self.build_ui()
        self.install_logger()
        self.log('就绪。填好账号与 AI 配置后点「登录并读取试卷」。')

    # ---------------------------------------------------------------- 配置

    def config_path(self):
        return os.path.join(app_dir(), CONFIG_NAME)

    def load_config(self):
        cfg = dict(DEFAULT_CONFIG)
        cfg['ai'] = dict(DEFAULT_CONFIG['ai'])
        path = self.config_path()
        if os.path.exists(path):
            try:
                with open(path, 'r', encoding='utf-8') as fh:
                    data = yaml.load(fh, Loader=yaml.FullLoader) or {}
                cfg.update({k: v for k, v in data.items() if k != 'ai'})
                cfg['ai'].update(data.get('ai') or {})
            except Exception as exc:
                logger.warning(f'读取配置失败：{exc}')
        return cfg

    def save_config(self):
        cfg = {
            'username': self.var_user.get().strip(),
            'password': self.var_pwd.get(),
            'ai': {
                'base_url': self.var_base.get().strip(),
                'model': self.var_model.get().strip(),
                'apikey': self.var_key.get().strip(),
            },
            'driver_type': self.var_driver.get(),
            'sleep_time': self.int_sleep(),
        }
        try:
            with open(self.config_path(), 'w', encoding='utf-8') as fh:
                yaml.safe_dump(cfg, fh, allow_unicode=True, sort_keys=False)
            self.log(f'配置已保存：{self.config_path()}')
        except Exception as exc:
            messagebox.showerror(APP_TITLE, f'保存失败：{exc}')

    def int_sleep(self):
        try:
            return max(0, int(self.var_sleep.get()))
        except ValueError:
            return 10

    # ---------------------------------------------------------------- 界面

    def build_ui(self):
        pad = {'padx': 6, 'pady': 4}

        top = ttk.LabelFrame(self.root, text='账号')
        top.pack(fill='x', padx=10, pady=(10, 4))
        self.var_user = tk.StringVar(value=self.cfg.get('username', ''))
        self.var_pwd = tk.StringVar(value=self.cfg.get('password', ''))
        ttk.Label(top, text='用户名').grid(row=0, column=0, sticky='w', **pad)
        ttk.Entry(top, textvariable=self.var_user, width=26).grid(row=0, column=1, sticky='w', **pad)
        ttk.Label(top, text='密码').grid(row=0, column=2, sticky='w', **pad)
        ttk.Entry(top, textvariable=self.var_pwd, width=26, show='*').grid(row=0, column=3, sticky='w', **pad)
        ttk.Label(top, text='浏览器').grid(row=0, column=4, sticky='w', **pad)
        self.var_driver = tk.StringVar(value=self.cfg.get('driver_type', 'edge'))
        ttk.Combobox(top, textvariable=self.var_driver, values=['edge', 'chrome', 'firefox'],
                     width=10, state='readonly').grid(row=0, column=5, sticky='w', **pad)

        ai = ttk.LabelFrame(self.root, text='AI 模型')
        ai.pack(fill='x', padx=10, pady=4)
        self.var_base = tk.StringVar(value=self.cfg['ai'].get('base_url', ''))
        self.var_model = tk.StringVar(value=self.cfg['ai'].get('model', ''))
        self.var_key = tk.StringVar(value=self.cfg['ai'].get('apikey', ''))
        ttk.Label(ai, text='Base URL').grid(row=0, column=0, sticky='w', **pad)
        ttk.Entry(ai, textvariable=self.var_base, width=46).grid(row=0, column=1, columnspan=3, sticky='we', **pad)
        ttk.Label(ai, text='模型').grid(row=0, column=4, sticky='w', **pad)
        ttk.Entry(ai, textvariable=self.var_model, width=18).grid(row=0, column=5, sticky='w', **pad)
        ttk.Label(ai, text='API Key').grid(row=1, column=0, sticky='w', **pad)
        ttk.Entry(ai, textvariable=self.var_key, width=46, show='*').grid(row=1, column=1, columnspan=3, sticky='we', **pad)
        ttk.Label(ai, text='提交前等待(秒)').grid(row=1, column=4, sticky='w', **pad)
        self.var_sleep = tk.StringVar(value=str(self.cfg.get('sleep_time', 10)))
        ttk.Spinbox(ai, from_=0, to=120, textvariable=self.var_sleep, width=8).grid(row=1, column=5, sticky='w', **pad)
        ai.columnconfigure(1, weight=1)

        bar = ttk.Frame(self.root)
        bar.pack(fill='x', padx=10, pady=4)
        ttk.Button(bar, text='保存配置', command=self.save_config).pack(side='left', padx=4)
        self.btn_login = ttk.Button(bar, text='登录并读取试卷', command=self.on_login)
        self.btn_login.pack(side='left', padx=4)
        self.btn_refresh = ttk.Button(bar, text='刷新列表', command=self.on_refresh, state='disabled')
        self.btn_refresh.pack(side='left', padx=4)
        self.btn_start = ttk.Button(bar, text='开始答题', command=self.on_start, state='disabled')
        self.btn_start.pack(side='left', padx=4)
        self.btn_submit = ttk.Button(bar, text='单独提交当前试卷', command=self.on_submit, state='disabled')
        self.btn_submit.pack(side='left', padx=4)
        self.btn_stop = ttk.Button(bar, text='停止', command=self.on_stop, state='disabled')
        self.btn_stop.pack(side='left', padx=4)
        self.var_autosubmit = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text='答完自动提交', variable=self.var_autosubmit).pack(side='left', padx=10)

        mid = ttk.LabelFrame(self.root, text='试卷（模拟练习 / 正式考试）')
        mid.pack(fill='both', expand=True, padx=10, pady=4)
        cols = ('kind', 'name', 'info')
        self.tree = ttk.Treeview(mid, columns=cols, show='headings', height=8)
        for c, t, w in (('kind', '类型', 90), ('name', '名称', 420), ('info', '信息', 320)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor='w')
        self.tree.pack(fill='both', expand=True, side='left')
        sb = ttk.Scrollbar(mid, orient='vertical', command=self.tree.yview)
        sb.pack(side='right', fill='y')
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.bind('<Double-1>', lambda e: self.on_start())

        low = ttk.LabelFrame(self.root, text='日志')
        low.pack(fill='both', expand=True, padx=10, pady=(4, 10))
        self.txt = scrolledtext.ScrolledText(low, height=14, wrap='word', state='disabled',
                                            font=('Consolas', 9))
        self.txt.pack(fill='both', expand=True)

        self.var_status = tk.StringVar(value='就绪')
        tk.Label(self.root, textvariable=self.var_status, anchor='w',
                 relief='sunken').pack(fill='x', side='bottom')

    def install_logger(self):
        logger.remove()
        logger.add(LogSink(self.log_queue), format='{time:HH:mm:ss} | {level: <8} | {message}',
                   level='INFO', colorize=False)
        self.root.after(120, self.pump_logs)

    def pump_logs(self):
        try:
            while True:
                line = self.log_queue.get_nowait()
                self.txt.configure(state='normal')
                self.txt.insert('end', line)
                self.txt.see('end')
                self.txt.configure(state='disabled')
        except queue.Empty:
            pass
        self.root.after(120, self.pump_logs)

    def log(self, msg, level='info'):
        getattr(logger, level, logger.info)(msg)

    # ---------------------------------------------------------------- 任务

    def set_busy(self, busy, status=None):
        state = 'disabled' if busy else 'normal'
        self.btn_login.configure(state=state)
        self.btn_refresh.configure(state='disabled' if busy else 'normal')
        self.btn_start.configure(state='disabled' if busy else 'normal')
        self.btn_submit.configure(state='disabled' if busy else 'normal')
        self.btn_stop.configure(state='normal' if busy else 'disabled')
        if status:
            self.var_status.set(status)

    def run_worker(self, fn, done_status='完成'):
        if self.worker is not None and self.worker.is_alive():
            messagebox.showinfo(APP_TITLE, '上一个任务还在跑，先点「停止」等它退出。')
            return

        def wrapper():
            try:
                fn()
                self.var_status.set(done_status)
            except Exception as exc:  # noqa: BLE001
                name = type(exc).__name__
                if name == 'Stopped' or 'Stopped' in name:
                    self.log('已停止', 'warning')
                    self.var_status.set('已停止')
                else:
                    self.log(f'出错：{name}: {exc}', 'error')
                    self.var_status.set(f'出错：{exc}')
            finally:
                self.root.after(0, lambda: self.set_busy(False))

        self.stop_event.clear()
        self.worker = threading.Thread(target=wrapper, daemon=True)
        self.set_busy(True, '运行中…')
        self.worker.start()

    def ensure_core(self):
        from itest_core import ITestCore
        if self.core is not None:
            return self.core
        user = self.var_user.get().strip()
        pwd = self.var_pwd.get()
        if not user or not pwd:
            raise RuntimeError('先填用户名和密码')
        self.core = ITestCore(
            username=user, password=pwd,
            api_key=self.var_key.get().strip(),
            model=self.var_model.get().strip() or 'deepseek-chat',
            base_url=self.var_base.get().strip() or 'https://api.deepseek.com/v1',
            driver_type=self.var_driver.get() or 'edge',
            stop_event=self.stop_event,
            ask_code=self.ask_code,
            driver_path=resource_dir(),
        )
        return self.core

    def ask_code(self):
        """考试码：阻塞当前 worker 等主线程弹框。"""
        result = {}

        def ask():
            dlg = tk.Toplevel(self.root)
            dlg.title('需要考试码')
            dlg.geometry('320x130')
            dlg.transient(self.root)
            ttk.Label(dlg, text='这场考试需要六位考试码：').pack(padx=12, pady=10)
            var = tk.StringVar()
            ent = ttk.Entry(dlg, textvariable=var, width=20)
            ent.pack(); ent.focus_set()

            def ok():
                result['code'] = var.get().strip()
                dlg.destroy()

            ttk.Button(dlg, text='确定', command=ok).pack(pady=8)
            self.root.wait_window(dlg)

        self.root.after(0, ask)
        while not result:
            time.sleep(0.1)
        return result.get('code', '')

    def on_login(self):
        self.save_config()

        def job():
            core = self.ensure_core()
            core.login()
            self.reload_rows(core)

        self.run_worker(job, '登录完成')

    def on_refresh(self):
        def job():
            core = self.ensure_core()
            self.reload_rows(core)

        self.run_worker(job, '列表已刷新')

    def reload_rows(self, core):
        self.rows = []
        mocks = []
        exams = []
        try:
            mocks = core.get_mocks()
        except Exception as exc:
            self.log(f'读取模拟练习失败：{exc}', 'warning')
        for m in mocks:
            self.rows.append({
                'kind': '模拟练习',
                'name': m.get('name', ''),
                'info': f"次数 {m.get('times', '-')} / 得分 {m.get('score', '-')}",
                'raw': m,
            })
        try:
            exams = core.get_exams()
        except Exception as exc:
            self.log(f'读取考试列表失败：{exc}', 'warning')
        for e in exams:
            self.rows.append({
                'kind': '正式考试',
                'name': e.get('examName') or e.get('name') or str(e.get('ksdId', '')),
                'info': f"ksdId {e.get('ksdId', '-')}" + ('（需考试码）' if e.get('examCodeFlag') else ''),
                'raw': e,
            })
        self.root.after(0, self.fill_tree)

    def fill_tree(self):
        self.tree.delete(*self.tree.get_children())
        for i, row in enumerate(self.rows):
            self.tree.insert('', 'end', iid=str(i), values=(row['kind'], row['name'], row['info']))
        self.log(f'列表：{len(self.rows)} 条')

    def selected_row(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo(APP_TITLE, '先在列表里选一张试卷')
            return None
        return self.rows[int(sel[0])]

    def on_start(self):
        row = self.selected_row()
        if not row:
            return
        auto = self.var_autosubmit.get()
        sleep_s = self.int_sleep()

        def job():
            core = self.ensure_core()
            if core.session is None:
                core.login()
            if row['kind'] == '模拟练习':
                core.enter_mock(row['raw'])
            else:
                core.enter_exam(row['raw'])
            ans = core.ask_ai()
            core.fill(ans)
            if auto:
                core.submit(sleep_time=sleep_s)

        self.run_worker(job, '本张试卷处理完毕')

    def on_submit(self):
        sleep_s = self.int_sleep()

        def job():
            if self.core is None:
                raise RuntimeError('还没有打开任何试卷')
            self.core.submit(sleep_time=sleep_s)

        self.run_worker(job, '已提交')

    def on_stop(self):
        self.stop_event.set()
        self.log('已请求停止，等当前步骤结束…', 'warning')
        self.var_status.set('正在停止…')


def main():
    # 音频转码、vosk 模型、edgedriver 都按工作目录找，先把工作目录钉在程序所在目录
    try:
        os.chdir(resource_dir())
    except Exception:
        pass
    root = tk.Tk()
    try:
        style = ttk.Style()
        if 'vista' in style.theme_names():
            style.theme_use('vista')
    except Exception:
        pass
    App(root)
    root.mainloop()


if __name__ == '__main__':
    main()
