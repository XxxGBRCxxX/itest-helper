"""页面内 JS 探针：读分页模型、收集题目、写答案、核对答题卡、整段录音。

这些脚本按 iTEST 答题页的既有约定写（两个参考实现都用同一套）：
  * 分页：`#main-content .itest-section[pageNumber]`，总页数 = 各 section 的 pageNumber 之和，
          当前页 = `ITest.Answer.curPageNumber`；
  * 题目控件：带 `qid` 属性的 input/textarea/contenteditable，选择题另有 `qsubindex`；
  * 答题卡：`#datika li`，已作答带 `xn` 类；
  * 完形填空：下拉另写隐藏域 `selIntVal`；
  * 改错：除了 value 还要同步 `value` 属性，否则网站判为未作答。

所有脚本都写成「尽量多认、认不出就报出来」的风格：不猜、不静默跳过。
"""

JS_PAGE_MODEL = r"""
() => {
  const out = { curPage: 1, totalPages: 0, sections: [] };
  try {
    const A = window.ITest && window.ITest.Answer;
    if (A && A.curPageNumber) out.curPage = Number(A.curPageNumber) || 1;
  } catch (e) {}
  const secs = [...document.querySelectorAll('#main-content .itest-section')];
  let total = 0;
  secs.forEach((s, i) => {
    const raw = s.getAttribute('pageNumber') || s.dataset.pageNumber || '0';
    const n = parseInt(raw, 10) || 0;
    total += n;
    out.sections.push({ index: i, id: s.id || '', pageNumber: n });
  });
  if (total === 0) {
    // 兜底：有的卷子把页数写在答题卡里
    const li = document.querySelectorAll('#datika li');
    if (li.length) total = li.length;
  }
  out.totalPages = total;
  return out;
}
"""

JS_COLLECT_QUESTIONS = r"""
() => {
  const out = [];
  const seen = new Set();
  const visible = (el) => {
    if (!el) return false;
    const r = el.getBoundingClientRect();
    const st = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && st.visibility !== 'hidden' && st.display !== 'none';
  };
  const numOf = (el) => {
    // 题号：优先找 .qno / .question-title 里的数字，其次找最近的祖先文本前缀 "12."
    let node = el;
    for (let i = 0; i < 6 && node; i++, node = node.parentElement) {
      const t = node.querySelector && node.querySelector('.qno,.qnum,.question-title,.title');
      if (t) {
        const m = (t.textContent || '').match(/(\d+)/);
        if (m) return m[1];
      }
      const own = (node.textContent || '').trim().slice(0, 12);
      const m2 = own.match(/^(\d+)\s*[.、．]/);
      if (m2) return m2[1];
    }
    return '';
  };

  const groups = new Map();
  document.querySelectorAll('[qid]').forEach((el) => {
    if (!visible(el)) return;
    const qid = el.getAttribute('qid');
    if (!qid) return;
    if (!groups.has(qid)) groups.set(qid, []);
    groups.get(qid).push(el);
  });

  let seq = 0;
  groups.forEach((els, qid) => {
    seq += 1;
    const first = els[0];
    const tag = first.tagName.toLowerCase();
    const type = (first.getAttribute('type') || '').toLowerCase();
    const editable = first.isContentEditable;
    let qtype = 'input';
    const options = [];

    if (tag === 'select') {
      qtype = 'dropdown';
      [...first.options].forEach((o, i) => options.push({ key: String(i), value: o.value, label: o.textContent.trim() }));
    } else if (type === 'radio' || type === 'checkbox') {
      qtype = type === 'radio' ? 'single' : 'multiple';
      els.forEach((e) => {
        const label = e.closest('label') || document.querySelector(`label[for='${e.id}']`);
        options.push({
          key: e.getAttribute('qsubindex') || e.value,
          value: e.value,
          label: (label ? label.textContent : e.getAttribute('aria-label') || '').trim().slice(0, 120),
        });
      });
    } else if (tag === 'textarea' || editable) {
      qtype = 'write';
    }

    const current = els.map((e) => (type === 'radio' || type === 'checkbox') ? (e.checked ? '1' : '') : (e.value || e.textContent || ''));

    out.push({
      qid,
      num: numOf(first) || String(seq),
      qtype,
      tag,
      options,
      current,
      subindexes: els.map((e) => e.getAttribute('qsubindex') || ''),
    });
  });
  return out;
}
"""

JS_FILL_ANSWERS = r"""
(answers) => {
  const written = [];
  const missed = [];
  const fire = (el, types) => {
    types.forEach((t) => {
      if (t === 'input' || t === 'change') {
        el.dispatchEvent(new Event(t, { bubbles: true }));
      } else if (t === 'click') {
        el.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, view: window }));
      } else if (t === 'focus' || t === 'blur') {
        el.dispatchEvent(new FocusEvent(t, { bubbles: true }));
      }
    });
  };
  const setNativeValue = (el, value) => {
    const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const desc = Object.getOwnPropertyDescriptor(proto, 'value');
    if (desc && desc.set) desc.set.call(el, value); else el.value = value;
  };
  const answerOf = (a) => {
    if (a === null || a === undefined) return '';
    if (Array.isArray(a)) return a.join('');
    return String(a);
  };

  answers.forEach((item) => {
    try {
      const qid = item.qid;
      const els = [...document.querySelectorAll(`[qid='${qid}']`)].filter((e) => {
        const r = e.getBoundingClientRect();
        return r.width > 0 || r.height > 0;
      });
      if (!els.length) { missed.push(item.num || qid); return; }

      const answer = answerOf(item.answer ?? item.ans);
      const qtype = item.qtype || 'input';

      if (qtype === 'single' || qtype === 'multiple') {
        const keys = answer.toUpperCase().replace(/[^A-Z0-9]/g, '').split('');
        let hit = 0;
        keys.forEach((k) => {
          const el = els.find((e) => {
            const sub = (e.getAttribute('qsubindex') || '').toUpperCase();
            const val = (e.value || '').toUpperCase();
            const label = (e.closest('label')?.textContent || '').trim().toUpperCase();
            return sub === k || val === k || label.startsWith(k);
          });
          if (!el) return;
          // iTEST 的选项是 label 包着 input，点 label 才真被 Vue 收到
          const label = el.closest('label');
          const target = label || el;
          if (!el.checked) {
            target.click();
            fire(target, ['click']);
          }
          if (!el.checked) { el.checked = true; fire(el, ['input', 'change']); }
          hit += 1;
        });
        if (hit) written.push(item.num || qid); else missed.push(item.num || qid);
        return;
      }

      if (qtype === 'dropdown') {
        const sel = els[0];
        const opt = [...sel.options].find((o) => {
          const t = (o.textContent || '').trim().toUpperCase();
          const v = String(o.value).toUpperCase();
          return t.startsWith(answer.toUpperCase()) || v === answer.toUpperCase();
        });
        if (!opt) { missed.push(item.num || qid); return; }
        sel.value = opt.value;
        fire(sel, ['input', 'change', 'blur']);
        const hidden = document.querySelector(`input[name='selIntVal'][qid='${qid}'], input[qid='${qid}'].selIntVal`);
        if (hidden) { setNativeValue(hidden, opt.value); fire(hidden, ['input', 'change']); }
        written.push(item.num || qid);
        return;
      }

      // 填空 / 写作 / 改错 / 翻译
      const el = els[0];
      if (el.isContentEditable) {
        el.textContent = answer;
        fire(el, ['input', 'change', 'blur']);
      } else {
        setNativeValue(el, answer);
        el.setAttribute('value', answer);   // 改错题：网站读属性，不写就判未作答
        fire(el, ['input', 'change', 'blur']);
      }
      written.push(item.num || qid);
    } catch (err) {
      missed.push(item.num || item.qid);
    }
  });

  return { written: written.length, missed };
}
"""

JS_VERIFY_CARD = r"""
() => {
  const items = [];
  const lis = [...document.querySelectorAll('#datika li')];
  lis.forEach((li, i) => {
    const text = (li.textContent || '').trim();
    const num = (text.match(/\d+/) || [String(i + 1)])[0];
    const cls = li.className || '';
    const answered = /\bxn\b/.test(cls) || li.getAttribute('data-answered') === '1';
    items.push({ num, answered, page: li.getAttribute('data-page') || li.dataset.page || '' });
  });
  const missing = items.filter((x) => !x.answered);
  return { total: items.length, answered: items.length - missing.length, missing, items };
}
"""

JS_GOTO_PAGE = r"""
(page) => {
  try {
    const A = window.ITest && window.ITest.Answer;
    if (A && typeof A.gotoPage === 'function') { A.gotoPage(page); return true; }
  } catch (e) {}
  // 退路：点答题卡里的题号
  const lis = [...document.querySelectorAll('#datika li')];
  const target = lis[page - 1];
  if (target) { target.click(); return true; }
  // 再退一步：点「下一题 / 上一题」直到到位
  try {
    const A = window.ITest && window.ITest.Answer;
    if (A) {
      const cur = Number(A.curPageNumber) || 1;
      const btn = document.querySelector(cur < page ? '#footer .next, #next' : '#footer .prev, #prev');
      if (btn) { btn.click(); return true; }
    }
  } catch (e) {}
  return false;
}
"""

JS_SANITIZE_TEXT = r"""
() => {
  const root = document.querySelector('#main-content') || document.body;
  const clone = root.cloneNode(true);
  // 去掉脚本、样式、倒计时、姓名学号、答题卡
  clone.querySelectorAll('script,style,#datika,.countdown,.timer,.user-info,.student-info').forEach((n) => n.remove());
  let text = clone.innerText || clone.textContent || '';
  text = text.replace(/\d{1,2}:\d{2}(:\d{2})?/g, ' ');           // 倒计时
  text = text.replace(/剩余时间[:：]?\s*/g, ' ');
  text = text.replace(/[ \t]{2,}/g, ' ');
  text = text.replace(/\n{3,}/g, '\n\n');
  return text;
}
"""

JS_RECORD_AUDIO = r"""
async () => {
  const media = [...document.querySelectorAll('audio,video')].filter((m) => {
    const r = m.getBoundingClientRect();
    return r.width > 0 || r.height > 0 || m.src;
  });
  if (!media.length) return null;
  const el = media[0];
  const stream = (el.captureStream && el.captureStream()) || null;
  let source = stream;
  if (!source) {
    try {
      const ctx = new AudioContext();
      const src = ctx.createMediaElementSource(el);
      const dest = ctx.createMediaStreamDestination();
      src.connect(dest);
      src.connect(ctx.destination);
      source = dest.stream;
    } catch (e) { return null; }
  }
  const mime = MediaRecorder.isTypeSupported('audio/webm;codecs=opus') ? 'audio/webm;codecs=opus' : 'audio/webm';
  const rec = new MediaRecorder(source, { mimeType: mime });
  const chunks = [];
  rec.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
  const stopped = new Promise((resolve) => { rec.onstop = () => resolve(); });
  try { el.currentTime = 0; } catch (e) {}
  try { await el.play(); } catch (e) {}
  rec.start(1000);
  const duration = Math.min(Math.max((el.duration || 600) * 1000 + 1500, 4000), 15 * 60 * 1000);
  await new Promise((r) => setTimeout(r, duration));
  rec.stop();
  await stopped;
  const blob = new Blob(chunks, { type: mime });
  const buf = await blob.arrayBuffer();
  let bin = '';
  const bytes = new Uint8Array(buf);
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
  return { audio: btoa(bin), mime };
}
"""
