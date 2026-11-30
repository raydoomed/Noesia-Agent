"""语音设置：音色、模型档位、开关落盘；API Key 跟其他供应商一样写进引擎的 `.env`。

语音设置只有一处真相：`data/settings/speech.json`。
- 音色 / 档位 / 开关 / 语音形态（纯语音 or 语音互动）都是**界面的选择**，全在这里；
- API Key 是**凭证**，和其他供应商的键放在同一个 `data/NoesiaHome/.env`，不放 json。

以前 `app.json` 里还有一份 `tts` 段当「出厂默认」，于是同一个键两处都有、谁盖谁全看代码；
其中 `output_format` / `sample_rate` 两个键从没有人读过（四家的采样率各自写在代码里），已经一并删掉。
首次运行由 `_TEMPLATE` 写全所有键；文件在但缺键就当场报错，不拿代码默认值悄悄兜底。

这里不 import 引擎的 `noesia_cli.config`：那是引擎进程的包（只有 `src/engine` 在它的 sys.path
上），界面进程去 import 会把引擎整套配置加载逻辑拉进来。只按同样的格式读写那一行。
"""

from __future__ import annotations

import json
import logging
import re
import threading
import urllib.error
import urllib.request
from pathlib import Path

from app import doubao_voices, env_keys
from app.doubao_voices import DOUBAO_VOICES as DOUBAO_LIST
from app.prefs_io import atomic_write_json, read_json
from settings import ConfigError, runtime_resolver

PREFS_PATH = "data/settings/speech.json"

logger = logging.getLogger(__name__)

_KEY_TEXT = re.compile(r"(?<![A-Za-z0-9])(?:sk|ak|xk)[-_][^\s\"',;}]+")
_BEARER_TEXT = re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{8,}")


def _log_rejection(provider: str, code, body: str = "") -> None:
    """错误支线各留一条日志：界面只挑中文原文显示，日志才是事后追「哪一步被哪家拒的」的地方。

    Key 与 Bearer 一律打码；正文截到 300 字（服务端偶尔吐整页 HTML）。
    """
    text = " ".join(str(body or "").split()) or "(空)"
    text = _KEY_TEXT.sub("sk_***", text)
    text = _BEARER_TEXT.sub(r"\1 ***", text)
    logger.warning("[语音] %s 返回 %s：%s", provider, code, text[:300])


def _env_shown() -> str:
    """`.env` 的展示路径：默认 home 下是仓库相对的 `data/NoesiaHome/.env`；`NOESIA_HOME` 指到仓库外就显示绝对路径。"""
    path = env_keys.env_file()
    try:
        return path.relative_to(env_keys.REPO_ROOT).as_posix()
    except ValueError:
        return path.as_posix()


VOICES_URL = "https://api.elevenlabs.io/v1/voices"
ELEVENLABS_URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"


class SpeechError(RuntimeError):
    """语音相关失败（网络 / 额度 / 音色 / 资源），消息直接可以给用户看。"""

DOUBAO_URL = doubao_voices.url()
DOUBAO_SAMPLE_RATE = 48000

# DeepSeek 只有一把 API Key（platform.deepseek.com 拿）。`.env` 里分两个变量名，是为了让
# 「语音」和「语言模型」各管各的：这里的 DEEPSEEK_TTS_API_KEY 只给语音读，模型的
# DEEPSEEK_API_KEY 归引擎那张表，两边互不代填。
DEEPSEEK_URL = "https://api.deepseek.com/v1/tools/tts"
DEEPSEEK_SAMPLE_RATE = 24000
DEEPSEEK_VOICES: tuple[dict, ...] = (
    {"id": "stella", "name": "Stella（官方默认）"},
    {"id": "tide", "name": "Tide"},
)

PROVIDERS = [
    ("elevenlabs", "ElevenLabs（按字符计费）"),
    ("doubao", "豆包语音 2.0（按字数计费）"),
    ("deepseek", "DeepSeek 语音（按字符计费）"),
    ("edge", "Edge 在线朗读（免费）"),
]
KEYED_PROVIDERS = ("elevenlabs", "doubao", "deepseek")
DOUBAO_VOICES: tuple[dict, ...] = DOUBAO_LIST
EDGE_VOICES = [
    {"id": "zh-CN-XiaoxiaoNeural", "name": "晓晓 · 女 · 温柔"},
    {"id": "zh-CN-XiaoyiNeural", "name": "晓伊 · 女 · 活泼"},
    {"id": "zh-CN-YunxiNeural", "name": "云希 · 男 · 清朗"},
    {"id": "zh-CN-YunjianNeural", "name": "云健 · 男 · 浑厚"},
    {"id": "zh-CN-YunyangNeural", "name": "云扬 · 男 · 播音"},
    {"id": "zh-CN-YunxiaNeural", "name": "云夏 · 男 · 少年"},
]

DEFAULT_ELEVENLABS_VOICE = ""
_TEMPLATE: dict = {
    "enabled": True,
    "mode": "plain",
    "provider": "edge",
    "voice_id": "",
    "voice_name": "",
    "model_id": "eleven_v3",
    "voices": [],
    "voice_history": {},
    "model_history": {},
}
_REQUIRED = ("enabled", "mode", "provider", "voice_id", "voice_name", "model_id")


def path() -> Path:
    return runtime_resolver().resolve(PREFS_PATH)


def load() -> dict:
    """读 speech.json：没有就按模板写全一份；有但缺键就报错，不静默兜底。"""
    target = path()
    if not target.is_file():
        _write(json.loads(json.dumps(_TEMPLATE)))
        return json.loads(json.dumps(_TEMPLATE))
    stored = read_json(target, _REQUIRED, hint="（语音设置只有这一份，缺键不猜）")
    data = dict(_TEMPLATE)
    data.update(stored)
    for stale in ("output_format", "sample_rate"):
        data.pop(stale, None)
    data["voices"] = list(data.get("voices") or [])
    data["voice_history"] = dict(data.get("voice_history") or {})
    data["model_history"] = dict(data.get("model_history") or {})
    return data


_SAVE_LOCK = threading.Lock()


def _write(data: dict) -> None:
    """整份落盘：先写临时文件再改名（引擎随时可能在读，见 `prefs_io`）。"""
    atomic_write_json(path(), data)


def save(**changes) -> dict:
    """存音色/开关；`api_key=` 会被转去写 `.env`，不落在 json 里。"""
    changes = dict(changes)
    typed_key = changes.pop("api_key", None)
    provider_now = str(changes.get("provider") or "") or str(load()["provider"] or "edge")
    if typed_key is not None and str(typed_key).strip() and provider_now in KEYED_PROVIDERS:
        if not clean_api_key(str(typed_key)):
            raise ConfigError(
                "这把 Key 里有中文或空格以外的非英文字符，多半是复制时把说明文字带上了；"
                "只粘 sk-… 这一串"
            )
    with _SAVE_LOCK:
        data = load()
        for key in ("model_id", "voice_id", "voice_name"):
            if key in changes and not str(changes[key] or "").strip():
                changes.pop(key)
        if "model_id" in changes and (changes.get("provider") or data.get("provider")) == "doubao":
            known = doubao_voices.resources()
            if str(changes["model_id"]).strip() not in known:
                raise ConfigError(
                    f"豆包的资源 id 不认识：{changes['model_id']}；"
                    f"能填的是 {'、'.join(sorted(known))}（换资源时先在控制台开通）"
                )
        old_provider = str(data.get("provider") or "edge")
        history = dict(data.get("voice_history") or {})
        if data.get("voice_id"):
            history[old_provider] = {"id": data["voice_id"], "name": data.get("voice_name") or ""}
        data.update({key: value for key, value in changes.items() if key in _TEMPLATE})
        provider = data.get("provider") or "edge"
        models = dict(data.get("model_history") or {})
        if "model_id" in changes:
            models[provider] = str(data.get("model_id") or "").strip()
        elif "provider" in changes:
            data["model_id"] = models.get(provider) or (
                doubao_voices.default_resource() if provider == "doubao"
                else "" if provider == "deepseek"
                else _TEMPLATE["model_id"]
            )
        data["model_history"] = models
        if "provider" in changes and "voice_id" not in changes:
            picked = history.get(provider) or {}
            data["voice_id"] = str(picked.get("id") or "")
            data["voice_name"] = str(picked.get("name") or "")
        if data.get("voice_id"):
            history[provider] = {"id": data["voice_id"], "name": data.get("voice_name") or ""}
        data["voice_history"] = history
        _write(data)
    if typed_key is not None:
        write_api_key(str(typed_key), provider)
    return data


def remember_voice(provider: str, voice_id: str, voice_name: str = "") -> None:
    """记下某家引擎上次选的音色，不改变「现在用的是哪家」。

    用来让每家各自记住自己的选择：换引擎再换回来，不会掉回默认音色。
    """
    if not provider or not voice_id:
        return
    with _SAVE_LOCK:
        data = load()
        history = dict(data.get("voice_history") or {})
        history[provider] = {"id": voice_id, "name": voice_name or ""}
        data["voice_history"] = history
        _write(data)


def _doubao_model_id(value) -> str:
    """豆包的资源 id：认识就用，不认识就回落到默认资源。

    换引擎留下的档位（`eleven_v3`）、手改错的拼写都算不认识——宁可回落到默认，
    也不让一个拼错的资源 id 把整页设置读崩；真出错时合成本身会给人话提示。
    """
    known = doubao_voices.resources()
    text = str(value or "").strip()
    if text in known:
        return text
    return doubao_voices.default_resource()


def current() -> dict:
    """叠加后的生效值：用户选过就用用户的，没有就回落到该引擎的默认。"""
    data = load()
    provider = data["provider"] or "edge"
    models = dict(data.get("model_history") or {})
    if provider == "edge":
        default_voice = EDGE_VOICES[0]["id"]
    elif provider == "doubao":
        default_voice = DOUBAO_VOICES[0]["id"]
    elif provider == "deepseek":
        default_voice = DEEPSEEK_VOICES[0]["id"]
    else:
        default_voice = DEFAULT_ELEVENLABS_VOICE
    if provider not in ("edge", "doubao") and data["voice_id"] in {
        voice["id"] for voice in list(EDGE_VOICES) + list(DOUBAO_VOICES)
    }:
        data = dict(data, voice_id="")
    history = data.get("voice_history")
    return {
        "enabled": bool(data["enabled"]),
        "mode": "interactive" if data.get("mode") == "interactive" else "plain",
        "provider": provider,
        "voice_id": data["voice_id"] or default_voice,
        "voice_name": data["voice_name"] or "默认音色",
        "model_id": (
            _doubao_model_id(models.get("doubao") or data.get("model_id"))
            if provider == "doubao"
            else "" if provider == "deepseek"
            else (str(models.get(provider) or "") or _TEMPLATE["model_id"])
        ),
        "voices": list(data["voices"]),
        "history": dict(history) if isinstance(history, dict) else {},
    }


def _detail_note(text: str, limit: int = 80) -> str:
    """服务端原文只在含中文时才给用户看：英文 JSON / HTML 片段既看不懂又占满状态条。

    报错码本身（「DeepSeek 返回 500」）已经说清了是哪一层出的问题，
    原文留给日志，别让用户对着 `{"error":...}` 猜。
    """
    clean = " ".join((text or "").split())
    if not clean or not any("\u4e00" <= ch <= "\u9fff" for ch in clean):
        return ""
    return "：" + clean[:limit]


def elevenlabs_error_message(code: int, detail: str = "") -> str:
    """把 ElevenLabs 的 HTTP 状态码翻成人话：401 最常见，是额度用完而不是 Key 写错。"""
    _log_rejection("elevenlabs", code, detail)
    if code == 401:
        return (
            "ElevenLabs 不认这把 Key（401）：Key 不对，或者这个月的额度已经用完"
            "（免费版 1 万字符，用完也报 401，不会报 429）。去 elevenlabs.io 的订阅页看用量，"
            "或者先换豆包 / Edge 念。"
        )
    if code == 402:
        if "library" in detail.lower():
            return (
                "这个音色在 ElevenLabs 的公共音色库里，免费账号不能用 API 朗读；"
                "换一个预置音色，或用自己账号里的音色（升级套餐后库音色才可用）。"
            )
        return "这个音色要付费账号才能用（402）：换一个账号里自己的音色。"
    if code == 403:
        return "这把 Key 没有这个权限（403）。"
    if code == 429:
        return "请求太频繁被限流了（429），等一分钟再试。"
    if code == 404:
        return (
            "这个音色不在你的 ElevenLabs 账号里（404）：多半是配置里还留着别人的音色 id。"
            "去「设置 → 语音」重新选一个——清单是用你自己的 Key 拉的，选得到就念得出来。"
        )
    if 500 <= code < 600:
        return f"ElevenLabs 服务器出错（{code}），过一会儿再试。"
    return f"ElevenLabs 返回 {code}" + _detail_note(detail)


def doubao_error_message(code: int, message: str = "") -> str:
    """把豆包的返回码翻成人话：最常见的是资源没开通/音色和资源对不上，报错码看不懂。"""
    _log_rejection("doubao", code, message)
    text = f"{message or ''}"
    if "55000000" in text or "mismatched" in text.lower():
        return (
            "这个音色和资源对不上（55000000）：两种情况——①你的火山引擎账号没开通"
            f"「{doubao_voices.default_resource()}」这个语音合成资源；②音色属于别的资源。"
            "先去控制台开通，再回「设置 → 语音」确认豆包这档的资源 id 和音色都对得上。"
        )
    if code in (401, 403):
        return (
            f"豆包不认这把 Key（{code}）：检查 DOUBAO_API_KEY 有没有填错、"
            "以及这个账号有没有开通语音合成资源。"
        )
    if code == 429:
        return "请求太频繁被限流了（429），等一分钟再试。"
    if 500 <= code < 600:
        return f"豆包服务器出错（{code}），过一会儿再试。"
    detail = _detail_note(message)
    return f"豆包返回 {code}{detail}"


def deepseek_error_message(code: int, message: str = "") -> str:
    """把 DeepSeek 语音的返回码翻成人话：400 多半是内容审核，429 是并发顶了。"""
    _log_rejection("deepseek", code, message)
    text = f"{message or ''}"
    if code == 400:
        if "risk" in text.lower() or "审核" in text:
            return (
                "这段文字被 DeepSeek 的内容审核拦下了（400）：换个说法再念，"
                "或者这一句先跳过。"
            )
        return "DeepSeek 没有可念的内容（400）" + _detail_note(text)
    if code in (401, 403):
        return (
            f"DeepSeek 不认这把 Key（{code}）：检查 DEEPSEEK_TTS_API_KEY 有没有填错、"
            "以及这个账号还能不能用。"
        )
    if code == 429:
        return "并发到顶了（429）：DeepSeek 限制同时合成的请求数，等十几秒再试。"
    if code == 503:
        return "DeepSeek 语音服务繁忙（503），过一会儿再试。"
    if code == 504:
        return "DeepSeek 合成超时（504）：这段太长或者服务端排队，过一会儿再试。"
    if 500 <= code < 600:
        return f"DeepSeek 服务器出错（{code}），过一会儿再试。"
    return f"DeepSeek 返回 {code}" + _detail_note(text)


def fetch_voices(api_key: str = "") -> list[dict]:
    """从 ElevenLabs 拉音色清单（不产生字符消耗），并写进缓存。

    `api_key` 给「刚在界面上填了 Key、还没保存」的情况：那时 `.env` 里还没有它，
    只能用输入框里这一串去拉，否则首次安装永远选不到音色。
    """
    key = (api_key or "").strip() or _api_key("elevenlabs")
    request = urllib.request.Request(VOICES_URL, headers={"xi-api-key": key})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            payload = json.loads(response.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:300]
        _log_rejection("elevenlabs", exc.code, body)
        raise RuntimeError(elevenlabs_error_message(exc.code, body)) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"连不上 ElevenLabs：{exc.reason}") from exc

    voices = []
    for item in payload.get("voices") or []:
        voice_id = str(item.get("voice_id") or "")
        if not voice_id:
            continue
        labels = item.get("labels") or {}
        voices.append({
            "id": voice_id,
            "name": str(item.get("name") or "未命名"),
            "category": str(item.get("category") or ""),
            "labels": {key: str(labels.get(key) or "")
                       for key in ("language", "gender", "accent") if labels.get(key)},
        })
    save(voices=voices)
    return voices


def usable_default_voice(voices: list[dict]) -> str:
    """账号清单里挑一个「现在就能念」的：优先 premade（免费套餐也能用），没有就用第一个。

    这是给「选了 ElevenLabs 但音色还是空」兜底用的：值来自用户自己的账号，代码里不留任何音色 id。
    """
    if not voices:
        return ""
    free = [item for item in voices if str(item.get("category") or "") == "premade"]
    return str((free or voices)[0].get("id") or "")


# ---------- API Key：NoesiaHome/.env ----------


def env_key_name(provider: str = "") -> str:
    """这个引擎的 Key 在 `.env` 里叫什么名字：只有 `env_keys.PROVIDERS` 一张表说了算。"""
    return env_keys.env_key(provider or load()["provider"])


def read_api_key(provider: str = "") -> str:
    return env_keys.read_provider(provider or load()["provider"])


def write_api_key(raw: str, provider: str = "") -> bool:
    """更新 `.env` 里那一行（没有就追加）。返回是否真的写了。

    Edge 这类没有 Key 的引擎：没有地方可写，直接返回 False，不抛异常
    （界面上哪怕把 Key 跟 Edge 一起提交，也不能把保存整条流程带崩）。
    """
    key = clean_api_key(raw)
    if not key:
        return False
    provider = provider or load()["provider"]
    if provider not in KEYED_PROVIDERS:
        return False
    env_keys.write_provider(provider, key)
    return True


def clean_api_key(raw: str) -> str:
    """粘进来的键去掉空白；含中文的直接丢（那是把提示语当键贴了）。"""
    key = "".join(raw.split())
    return key if key and key.isascii() else ""


def key_status(provider: str = "") -> tuple[bool, str]:
    """(有没有键, 来源说明)。不暴露键本身。"""
    if (provider or load()["provider"]) not in KEYED_PROVIDERS:
        return True, "这个引擎不用 Key（Edge 直接出声音）"
    name = env_key_name(provider)
    if read_api_key(provider):
        env_path = env_keys.env_file()
        if env_path.is_file() and name in env_path.read_text(encoding="utf-8", errors="replace"):
            return True, f"已保存（{_env_shown()} 里的 {name}）"
        return True, f"来自环境变量 {name}"
    return False, f"还没填：粘贴 {name} 的值"


def missing_key_message(provider: str = "") -> str:
    """缺 Key 时给用户看的那句话（界面和语音条共用一份，别两处写不一样的）。"""
    if (provider or load()["provider"]) == "doubao":
        return (
            "缺少 API Key：在「设置 → 语音」里填豆包的 Key（DOUBAO_API_KEY）；"
            "也可以改选免费的 Edge TTS（不用 Key），或者直接关掉语音开关。"
        )
    if (provider or load()["provider"]) == "deepseek":
        return (
            "缺少 API Key：在「设置 → 语音」的 DeepSeek 那块填 DeepSeek 的 API Key"
            "（DEEPSEEK_TTS_API_KEY）。跟模型那边是同一把 Key，只是分两个变量名各管各的。"
            "也可以改选免费的 Edge TTS（不用 Key），或者直接关掉语音开关。"
        )
    return "缺少 API Key：在「设置 → 语音」里填 ElevenLabs 的 Key；也可以改选免费的 Edge TTS（不用 Key），或者直接关掉语音开关。"


def _api_key(provider: str = "") -> str:
    key = read_api_key(provider)
    if not key:
        raise SpeechError(missing_key_message(provider))
    if not key.isascii() or any(ch.isspace() for ch in key):
        raise SpeechError("API Key 里混了中文或空格，重新粘贴一次（只要 sk_ 开头那一串）")
    return key
