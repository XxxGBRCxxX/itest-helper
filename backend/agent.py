"""后端入口：C# 用 stdin/stdout 逐行收发 JSON。

请求：{"id":1,"cmd":"run","params":{...}}
应答：{"id":1,"ok":true,"data":{...}} / {"id":1,"ok":false,"error":"..."}
事件：{"event":"log","msg":"..."}、{"event":"progress","page":3,"total":8,"text":"..."}
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import traceback

from core import Agent, AgentError, Stopped

_out_lock = threading.Lock()


def emit(obj) -> None:
    line = json.dumps(obj, ensure_ascii=False)
    with _out_lock:
        sys.stdout.write(line + '\n')
        sys.stdout.flush()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--config', required=True, help='JSON 配置文件路径')
    args = ap.parse_args()

    with open(args.config, 'r', encoding='utf-8') as fh:
        config = json.load(fh)

    stop_flag = threading.Event()
    agent = Agent(emit=emit, config=config, stop_flag=stop_flag)
    emit({'event': 'ready', 'version': config.get('version', '')})

    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        req_id = None
        try:
            req = json.loads(raw)
            req_id = req.get('id')
            cmd = req.get('cmd', '')
            p = req.get('params') or {}

            if cmd == 'ping':
                data = {'pong': True}
            elif cmd == 'login':
                data = agent.login(p.get('username', ''), p.get('password', ''),
                                   p.get('driver_type', 'edge'), bool(p.get('headless', False)))
            elif cmd == 'list':
                data = {'papers': agent.list_papers()}
            elif cmd == 'enter':
                data = agent.enter(int(p.get('index', 0)), p.get('kind', 'auto'))
            elif cmd == 'run':
                data = agent.run(bool(p.get('auto_submit', False)), int(p.get('wait', 8)))
            elif cmd == 'submit':
                data = agent.submit()
            elif cmd == 'stop':
                stop_flag.set()
                data = {'stopped': True}
            elif cmd == 'close':
                agent.close()
                emit({'id': req_id, 'ok': True, 'data': {}})
                return 0
            else:
                raise AgentError(f'未知指令：{cmd}')

            emit({'id': req_id, 'ok': True, 'data': data})
        except Stopped:
            emit({'id': req_id, 'ok': False, 'error': '用户已停止'})
        except Exception as exc:  # noqa: BLE001
            emit({'id': req_id, 'ok': False, 'error': str(exc),
                  'trace': traceback.format_exc(limit=4)})
    return 0


if __name__ == '__main__':
    sys.exit(main())
