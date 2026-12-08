"""整段听力音频转写。

优先级：faster-whisper（small.en，CPU int8，质量最好）→ vosk 的英文模型目录（离线保底）。
两者都不用时明确报错，不返回空串冒充「听不清」。
"""
from __future__ import annotations

import base64
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FFMPEG = ROOT / 'lib' / 'ffmpeg.exe'
VOSK_MODEL = ROOT / 'model'


def _tmpdir() -> Path:
    d = ROOT / '.tmp'
    d.mkdir(parents=True, exist_ok=True)
    return d


def to_wav16k(audio_b64: str, suffix: str = '.webm') -> Path:
    raw = base64.b64decode(audio_b64)
    src = Path(tempfile.mkstemp(suffix=suffix, dir=str(_tmpdir()))[1])
    src.write_bytes(raw)
    dst = src.with_suffix('.wav')
    cmd = [str(FFMPEG), '-hide_banner', '-loglevel', 'error', '-y',
           '-i', str(src), '-ar', '16000', '-ac', '1', str(dst)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0 or not dst.exists():
        raise RuntimeError(f'ffmpeg 转码失败：{(proc.stderr or "").strip()[:300]}')
    return dst


class Transcriber:
    def __init__(self, log):
        self.log = log
        self._fw = None
        self._vosk = None

    def _faster_whisper(self):
        if self._fw is None:
            from faster_whisper import WhisperModel
            self.log('加载 faster-whisper small.en …')
            self._fw = WhisperModel('small.en', device='cpu', compute_type='int8')
        return self._fw

    def transcribe(self, audio_b64: str, mime: str = '') -> str:
        suffix = '.webm' if 'webm' in (mime or '') else '.mp4'
        wav = to_wav16k(audio_b64, suffix)
        try:
            try:
                model = self._faster_whisper()
                segments, _info = model.transcribe(str(wav), language='en', vad_filter=True)
                text = ' '.join(s.text.strip() for s in segments).strip()
                if text:
                    return text
                self.log('faster-whisper 没有转出内容，改用 vosk 重试')
            except ImportError:
                self.log('未安装 faster-whisper，改用 vosk')

            if self._vosk is None:
                from vosk import Model
                if not VOSK_MODEL.exists():
                    raise RuntimeError('既没有 faster-whisper，也没有 model/ 目录里的 vosk 模型')
                self._vosk = Model(str(VOSK_MODEL))
            import json as _json
            import wave

            from vosk import KaldiRecognizer
            wf = wave.open(str(wav), 'rb')
            rec = KaldiRecognizer(self._vosk, wf.getframerate())
            rec.SetWords(False)
            parts = []
            while True:
                data = wf.readframes(4000)
                if not data:
                    break
                if rec.AcceptWaveform(data):
                    parts.append(_json.loads(rec.Result()).get('text', ''))
            parts.append(_json.loads(rec.FinalResult()).get('text', ''))
            return ' '.join(p for p in parts if p).strip()
        finally:
            try:
                os.unlink(wav)
            except OSError:
                pass
