"""按页向模型要答案。

和旧版最大的不同：模型只负责「题号 → 答案」，选择器由程序自己按页面真实控件生成，
所以不会出现「模型给的 css 定位不到、静默填不上」。
"""
from __future__ import annotations

import json
import re
from typing import Dict, List

from openai import OpenAI

SYSTEM = """你是英语试卷答题引擎。用户给你一页试卷的文本和一份题目清单（JSON）。
你只输出 JSON：{"answers":[{"num":"题号","answer":"答案"}]}。
规则：
1. num 必须与清单里的 num 完全一致，不多不少。
2. 选择题只填选项字母，如 "A"；多选按字母顺序连写，如 "ACD"。
3. 填空题填要填入的单词或短语，不要加序号、不要加引号。
4. 写作/翻译题写完整正文，不要 Markdown，不要解释。
5. 完形填空（dropdown）填选项字母或选项文本，与清单里选项一致。
6. 看不清、拿不准时按最合理答案作答，绝不编造题号。
7. 只输出 JSON，不要代码块围栏。"""


class AiClient:
    def __init__(self, api_key: str, model: str, base_url: str):
        self.model = model
        self.client = OpenAI(api_key=api_key, base_url=base_url)

    def _chat(self, messages: List[dict]) -> str:
        resp = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            response_format={'type': 'json_object'},
            temperature=0.2,
        )
        return resp.choices[0].message.content or ''

    def solve_page(self, text: str, questions: List[dict],
                   transcript: Dict[str, str], page: int) -> List[dict]:
        brief = []
        for q in questions:
            item = {
                'num': q.get('num'),
                'qid': q.get('qid'),
                'type': q.get('qtype'),
            }
            if q.get('options'):
                item['options'] = [o.get('key') or o.get('label') for o in q['options']][:8]
                item['optionTexts'] = [o.get('label') for o in q['options']][:8]
            brief.append(item)

        hear = ''
        if transcript:
            hear = '\n\n【已转写的听力原文】\n' + '\n\n'.join(
                f'[{k}] {v[:4000]}' for k, v in transcript.items())

        user = (f"第 {page} 页。\n\n【题目清单】\n{json.dumps(brief, ensure_ascii=False)}\n"
                f"{hear}\n\n【页面文本】\n{text[:12000]}\n\n按规则输出 JSON。")
        raw = ''
        for attempt in range(3):
            try:
                raw = self._chat([
                    {'role': 'system', 'content': SYSTEM},
                    {'role': 'user', 'content': user},
                ])
                data = json.loads(self._strip_fence(raw))
                answers = data.get('answers') or data.get('ans') or []
                return self._attach(answers, questions)
            except Exception as exc:  # noqa: BLE001
                if attempt == 2:
                    raise
                user += f"\n\n（上一次输出不是有效 JSON：{exc}，请只输出 JSON 对象）"
        return []

    @staticmethod
    def _strip_fence(text: str) -> str:
        t = (text or '').strip()
        t = re.sub(r'^```(?:json)?\s*', '', t)
        t = re.sub(r'\s*```$', '', t)
        if not t.startswith('{'):
            m = re.search(r'\{.*\}', t, re.S)
            if m:
                t = m.group(0)
        return t

    @staticmethod
    def _attach(answers: List[dict], questions: List[dict]) -> List[dict]:
        by_num = {str(q.get('num')): q for q in questions}
        by_qid = {str(q.get('qid')): q for q in questions}
        out = []
        for a in answers:
            num = str(a.get('num', a.get('question', ''))).strip()
            q = by_num.get(num) or by_qid.get(str(a.get('qid', '')))
            if not q:
                continue
            out.append({
                'num': q.get('num'),
                'qid': q.get('qid'),
                'qtype': q.get('qtype'),
                'answer': a.get('answer', a.get('ans', '')),
            })
        return out
