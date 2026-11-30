"""语音互动的音频来源：一句话 → 24k 单声道 s16le PCM 分片，边合成边给。

纯语音和语音互动两档都从这里拿流：拿到第一片就能出声、能推给 Vidu 驱动口型。
provider 复用同一套设置（speech_prefs.current()），所以换音色/换引擎两边同步生效。

四家的流式来源各不相同：
- 豆包：`/api/v3/tts/unidirectional` 本身就是分行 JSON + base64 PCM（48k），直接边读边给
- Edge：edge-tts 的音频本来就是 chunk，但只有 mp3，得用 ffmpeg 管道增量解码
- ElevenLabs：HTTP 流式响应（pcm_16000），边读边重采样到 24k
- DeepSeek：`/v1/tools/tts` 指定 `format=pcm` 时回的就是 24k 单声道，读多少给多少
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Iterator, cast

logger = logging.getLogger(__name__)

import numpy as np
from scipy.signal import firwin, lfilter

from app.speech_prefs import SpeechError

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0

TARGET_RATE = 24000

SEGMENT_CHARS = 300


def _split_for_tts(text: str, limit: int = SEGMENT_CHARS) -> list[str]:
    """把长文本切成每段不超过 limit 字的几段，尽量在句子边界断开。"""
    text = text.strip()
    if not text:
        return []
    if len(text) <= limit:
        return [text]

    pieces: list[str] = []
    buf = ""
    for sentence in re.split(r"(?<=[。！？；\n])", text):
        if not sentence:
            continue
        if len(sentence) > limit and buf:
            pieces.append(buf)
            buf = ""
        while len(sentence) > limit:
            cut = max(sentence.rfind(mark, 0, limit) for mark in "，、：, ")
            if cut + 1 >= limit // 3:
                cut += 1
            else:
                cut = limit
            pieces.append(sentence[:cut])
            sentence = sentence[cut:]
        if len(buf) + len(sentence) > limit:
            if buf:
                pieces.append(buf)
            buf = sentence
        else:
            buf += sentence
    if buf:
        pieces.append(buf)
    return pieces


class Resampler:
    """把任意采样率转成 24k，分片调用，跨分片保留相位和尾巴。"""

    def __init__(self, source_rate: int, target_rate: int = TARGET_RATE) -> None:
        self.step = source_rate / target_rate
        self.buffer = np.zeros(0, dtype=np.float32)
        self.phase = 0.0
        self._taps: Any = None
        self._zi = np.zeros(100, dtype=np.float64)
        self._out_taps: Any = None
        self._out_zi = np.zeros(100, dtype=np.float64)
        if self.step > 1.0:
            # 降采样：切在目标奈奎斯特（按源速率的奈奎斯特换算），不然源里的高频折回来。
            self._taps = firwin(
                101, 0.9 * target_rate / source_rate, window=cast(Any, ("kaiser", 8.0))
            )
        elif self.step < 1.0:
            # 升采样：插值本身会造出镜像（16k 的 7k 在 24k 里落在 9k），只能在插值之后压，
            # 切点取源奈奎斯特——那是原来那一路的真上限。
            self._out_taps = firwin(
                101, 0.9 * source_rate / target_rate, window=cast(Any, ("kaiser", 8.0))
            )

    def push(self, pcm: bytes) -> bytes:
        """喂一段原始 PCM，返回重采样后的 24k PCM（可能为空，凑不满一个点）。"""
        if not pcm or self.step == 1.0:
            return pcm
        fresh = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
        if self._taps is not None:
            fresh, self._zi = lfilter(self._taps, [1.0], fresh, zi=self._zi)
        block = np.concatenate([self.buffer, fresh])
        out: list[float] = []
        while self.phase + 1 < len(block):
            index = int(self.phase)
            frac = self.phase - index
            out.append(block[index] * (1 - frac) + block[index + 1] * frac)
            self.phase += self.step
        if out:
            cut = int(self.phase)
            self.buffer = block[cut:]
            self.phase -= cut
            values = np.array(out, dtype=np.float64)
            if self._out_taps is not None:
                values, self._out_zi = lfilter(self._out_taps, [1.0], values, zi=self._out_zi)
            values = np.clip(values, -32768, 32767)
            return values.astype(np.int16).tobytes()
        self.buffer = block
        return b""


def _silent_reason(chosen: dict, name: str) -> str:
    """一句都没合成出来时说清为什么。

    豆包的非中文音色（英语、日语、泰语这些）只认自己那门语言：中文文本过去它回
    `code=20000000 OK` 加零字节音频，不报错、不出声，看着像程序坏了。
    """
    if chosen.get("provider") == "doubao":
        from app.speech_prefs import DOUBAO_VOICES

        voice_id = str(chosen.get("voice_id") or "")
        lang = next((str(v["lang"]) for v in DOUBAO_VOICES if v["id"] == voice_id), "")
        if "英语" in lang:
            return f"{name} 一个字节都没合成出来——豆包的英语音色只念英文，中文的回答它念不出来。换成中文音色就能念。"
        if lang and lang != "中文":
            return f"{name} 一个字节都没合成出来——豆包的{lang}音色只念{lang}，中文的回答它念不出来。换成中文音色就能念。"
    return f"{name} 一个字节都没合成出来，换个音色再试。"


def stream_pcm(text: str) -> Iterator[bytes]:
    """按当前语音设置流式合成，产出 24k 单声道 s16le 分片。

    整段文字多长都念完：超过 SEGMENT_CHARS 就分段合成，一段接一段，中间不断。
    有字要念、却一个字节都没合成出来，就是失败——不能让它安安静静跑完。
    """
    from app.speech_prefs import current

    chosen = current()
    provider = chosen.get("provider") or "edge"
    if provider == "edge":
        synth = _stream_edge
    elif provider == "doubao":
        synth = _stream_doubao
    elif provider == "deepseek":
        synth = _stream_deepseek
    else:
        synth = _stream_elevenlabs
    segments = _split_for_tts(text)
    produced = 0
    for segment in segments:
        for chunk in synth(segment, chosen):
            produced += len(chunk)
            yield chunk
    if segments and not produced:
        name = str(chosen.get("voice_name") or chosen.get("voice_id") or "这个音色")
        raise SpeechError(_silent_reason(chosen, name))


def _stream_doubao(text: str, chosen: dict) -> Iterator[bytes]:
    from app.doubao_voices import default_resource
    from app.speech_prefs import DOUBAO_SAMPLE_RATE, DOUBAO_URL, _api_key, doubao_error_message

    resource = str(chosen.get("model_id") or "").strip() or default_resource()
    body = json.dumps(
        {
            "req_params": {
                "text": text,
                "speaker": chosen["voice_id"],
                "audio_params": {"format": "pcm", "sample_rate": DOUBAO_SAMPLE_RATE},
            }
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        DOUBAO_URL,
        data=body,
        headers={
            "X-Api-Key": _api_key("doubao"),
            "X-Api-Resource-Id": resource,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    resampler = Resampler(DOUBAO_SAMPLE_RATE)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            for raw in response:
                line = raw.strip()
                if not line:
                    continue
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                chunk = message.get("data")
                if chunk:
                    pcm = resampler.push(base64.b64decode(chunk))
                    if pcm:
                        yield pcm
                if message.get("code") == 20000000:
                    return
                if message.get("code"):
                    raise SpeechError(doubao_error_message(
                        int(message.get("code") or 0), str(message.get("message") or "")
                    ))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise SpeechError(doubao_error_message(exc.code, detail)) from exc
    except urllib.error.URLError as exc:
        raise SpeechError(f"连不上豆包：{exc.reason}") from exc


def _stream_deepseek(text: str, chosen: dict) -> Iterator[bytes]:
    from app.speech_prefs import (
        DEEPSEEK_SAMPLE_RATE,
        DEEPSEEK_URL,
        _api_key,
        deepseek_error_message,
    )

    body = json.dumps(
        {"text": text, "voice_id": chosen["voice_id"], "format": "pcm"}
    ).encode("utf-8")
    request = urllib.request.Request(
        DEEPSEEK_URL,
        data=body,
        headers={
            "Authorization": f"Bearer {_api_key('deepseek')}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    resampler = Resampler(DEEPSEEK_SAMPLE_RATE)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            expected = int(response.headers.get("Content-Length") or 0)
            received = 0
            while True:
                block = response.read(8192)
                if not block:
                    break
                received += len(block)
                pcm = resampler.push(block)
                if pcm:
                    yield pcm
            if expected and received < expected:
                raise SpeechError(
                    "DeepSeek 这段音频没传完就断了：响应提前结束就算失败，这一句再念一次。"
                )
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise SpeechError(deepseek_error_message(exc.code, detail)) from exc
    except urllib.error.URLError as exc:
        raise SpeechError(f"连不上 DeepSeek：{exc.reason}") from exc


def _stream_edge(text: str, chosen: dict) -> Iterator[bytes]:
    try:
        import edge_tts
    except ImportError:
        raise SpeechError("没装 edge-tts：先 pip install edge-tts") from None

    try:
        decoder = subprocess.Popen(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
             "-f", "s16le", "-ar", str(TARGET_RATE), "-ac", "1", "pipe:1"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0,
            creationflags=_NO_WINDOW,
        )
    except FileNotFoundError:
        raise SpeechError(
            "没装 ffmpeg：朗读要用它把音频转成播放用的采样率，装好再试"
            "（winget install Gyan.FFmpeg 或官网下 zip）"
        ) from None
    stop = threading.Event()
    failure: list[BaseException] = []

    def pump() -> None:
        async def run() -> None:
            communicate = edge_tts.Communicate(text, chosen["voice_id"])
            async for piece in communicate.stream():
                if piece.get("type") == "audio" and decoder.stdin:
                    decoder.stdin.write(piece.get("data") or b"")
                    decoder.stdin.flush()

        try:
            asyncio.run(run())
        except Exception as exc:  # noqa: BLE001
            logger.exception("[朗读] 合成流出错")
            failure.append(exc)
        finally:
            stop.set()
            try:
                if decoder.stdin is not None:
                    decoder.stdin.close()
            except Exception:  # noqa: BLE001
                pass

    worker = threading.Thread(target=pump, daemon=True)
    worker.start()
    assert decoder.stdout is not None
    produced = 0
    try:
        while True:
            block = decoder.stdout.read(4096)
            if block:
                produced += 1
                yield block
                continue
            if stop.is_set() or decoder.poll() is not None:
                break
            time.sleep(0.01)
    finally:
        try:
            if decoder.poll() is None:
                decoder.kill()
            decoder.wait(timeout=5)
        except Exception:  # noqa: BLE001
            pass
        worker.join(timeout=2)
    if failure:
        # 合成中途断了：ffmpeg 只会照已经收到的部分解出一小段，剩下的字静默没了。
        if produced:
            raise SpeechError(
                "Edge 的合成流中途断了，这一句没念完：网络不稳或者语音服务暂时不可用，再试一次。"
            )
        raise SpeechError("Edge 没给出任何音频：网络不稳或者语音服务暂时不可用，再试一次。")


def _stream_elevenlabs(text: str, chosen: dict) -> Iterator[bytes]:
    from app.speech_prefs import ELEVENLABS_URL, _api_key, elevenlabs_error_message

    if not str(chosen.get("voice_id") or "").strip():
        raise SpeechError(
            "还没选 ElevenLabs 的音色：「设置 → 语音」里选一个（清单是用你自己的 Key 拉的），"
            "或者改选不用 Key 的 Edge。"
        )
    url = ELEVENLABS_URL.format(voice_id=chosen["voice_id"]) + "?output_format=pcm_16000"
    body = json.dumps({"text": text, "model_id": chosen["model_id"]}).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"xi-api-key": _api_key("elevenlabs"), "Content-Type": "application/json"},
        method="POST",
    )
    resampler = Resampler(16000)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            while True:
                block = response.read(4096)
                if not block:
                    return
                pcm = resampler.push(block)
                if pcm:
                    yield pcm
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise SpeechError(elevenlabs_error_message(exc.code, detail)) from exc
