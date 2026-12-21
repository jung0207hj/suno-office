#!/usr/bin/env python3
"""AI 사용량 수집기 (Muse · Claude · Gemini · ChatGPT)

PC에서 30분마다 실행되어 usage.json 을 만들고, GitHub 의 usage-data 브랜치에 올립니다.
휴대폰 홈화면 위젯(widget.html)이 그 JSON 을 읽어 링으로 보여줍니다.

사용법
  python collect.py              한 번 수집하고 업로드
  python collect.py --no-push    수집만 (usage.json 만 생성)
  python collect.py backup-claude   Claude 로그인 토큰 백업
  python collect.py install      30분마다 자동 실행 등록 (Windows 작업 스케줄러 / cron)
  python collect.py uninstall    자동 실행 해제

외부 패키지 없이 파이썬 표준 라이브러리만 씁니다.
"""
import datetime as dt
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG_PATH = HERE / "config.json"
OUT_PATH = HERE / "usage.json"
BACKUP_DIR = HERE / "backup"
TASK_NAME = "AI사용량위젯"

KST = dt.timezone(dt.timedelta(hours=9))


def now_iso():
    return dt.datetime.now(KST).isoformat(timespec="seconds")


def load_config():
    # USAGE_CONFIG=다른설정.json 으로 바꿔 쓸 수 있음 (GitHub Actions 는 config.actions.json)
    alt = os.environ.get("USAGE_CONFIG")
    if alt:
        return json.loads(Path(alt).read_text(encoding="utf-8"))
    if CONFIG_PATH.exists():
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    example = HERE / "config.example.json"
    return json.loads(example.read_text(encoding="utf-8"))


def clamp_pct(v):
    if v is None:
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return max(0.0, min(100.0, round(v, 1)))


def ring(label, pct, reset=None):
    return {"label": label, "pct": clamp_pct(pct), "reset": reset}


def expand_env(v):
    """'Bearer env:BISUH_CHAT_TOKEN' 처럼 값 안의 env:이름 을 환경변수 값으로 바꿉니다."""
    if not isinstance(v, str):
        return v
    return re.sub(r"env:([A-Za-z_][A-Za-z0-9_]*)", lambda m: os.environ.get(m.group(1), ""), v)


def card(cid, name, status="ok", outer=None, inner=None, extra=None, message=None):
    return {
        "id": cid,
        "name": name,
        "status": status,  # ok | setup | error
        "outer": outer,
        "inner": inner,
        "extra": extra,
        "message": message,
    }


def run(cmd, timeout=60):
    """명령을 실행해 (종료코드, 출력) 을 돌려줍니다. 명령이 없으면 (None, '')."""
    exe = shutil.which(cmd[0])
    if not exe:
        return None, ""
    try:
        p = subprocess.run(
            [exe] + cmd[1:],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return -1, "시간 초과"
    return p.returncode, (p.stdout or "") + ("\n" + p.stderr if p.stderr else "")


# ───────────────────────── Claude ─────────────────────────
# Settings > Usage 화면과 같은 값(5시간 한도, 주간 한도)을 주는 OAuth usage API 를 씁니다.
# 이 API 는 user:profile 권한이 있는 토큰만 받습니다.
# `claude setup-token` 으로 만든 토큰(CLAUDE_CODE_OAUTH_TOKEN)은 이 권한이 없어서 안 됩니다.

def claude_config_dir():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def claude_credentials():
    """claude auth login 으로 저장된 자격 증명(dict)을 읽습니다."""
    f = claude_config_dir() / ".credentials.json"
    if f.exists():
        try:
            return json.loads(f.read_text(encoding="utf-8")), str(f)
        except ValueError:
            pass
    if platform.system() == "Darwin":  # macOS 는 키체인에 저장
        code, out = run(["security", "find-generic-password", "-s", "Claude Code-credentials", "-w"])
        if code == 0 and out.strip():
            try:
                return json.loads(out.strip().splitlines()[0]), "macOS 키체인"
            except ValueError:
                pass
    return None, None


def collect_claude(cfg):
    name = cfg.get("name", "Claude")
    creds, _ = claude_credentials()
    oauth = (creds or {}).get("claudeAiOauth") or {}
    token = oauth.get("accessToken")
    if not token:
        msg = "auth login 필요"
        if os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
            msg = "auth login 필요"
        return card("claude", name, "setup", message=msg)

    scopes = oauth.get("scopes") or []
    if scopes and "user:profile" not in scopes:
        return card("claude", name, "setup", message="auth login 필요")

    exp = oauth.get("expiresAt")
    if exp and exp / 1000 < dt.datetime.now().timestamp():
        # 토큰은 claude 를 실행하면 자동으로 갱신됩니다.
        run(["claude", "auth", "status"], timeout=30)
        creds, _ = claude_credentials()
        token = ((creds or {}).get("claudeAiOauth") or {}).get("accessToken") or token

    req = urllib.request.Request(
        "https://api.anthropic.com/api/oauth/usage",
        headers={
            "Authorization": f"Bearer {token}",
            "anthropic-beta": "oauth-2025-04-20",
            "Content-Type": "application/json",
            "User-Agent": "usage-widget/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return card("claude", name, "setup", message="auth login 필요")
        return card("claude", name, "error", message=f"HTTP {e.code}")
    except Exception as e:  # 네트워크 등
        return card("claude", name, "error", message=type(e).__name__)

    week = data.get("seven_day") or {}
    five = data.get("five_hour") or {}
    return card(
        "claude",
        name,
        outer=ring("주", week.get("utilization"), week.get("resets_at")),
        inner=ring("5h", five.get("utilization"), five.get("resets_at")),
    )


def backup_claude():
    """기존 Claude 토큰(setup-token 환경변수, 자격 증명 파일)을 backup/ 에 복사합니다."""
    BACKUP_DIR.mkdir(exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    saved = []

    env_tok = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN")
    if env_tok:
        p = BACKUP_DIR / f"CLAUDE_CODE_OAUTH_TOKEN-{stamp}.txt"
        p.write_text(env_tok + "\n", encoding="utf-8")
        saved.append(p)

    f = claude_config_dir() / ".credentials.json"
    if f.exists():
        p = BACKUP_DIR / f"credentials-{stamp}.json"
        shutil.copy2(f, p)
        saved.append(p)
    elif platform.system() == "Darwin":
        code, out = run(["security", "find-generic-password", "-s", "Claude Code-credentials", "-w"])
        if code == 0 and out.strip():
            p = BACKUP_DIR / f"keychain-credentials-{stamp}.json"
            p.write_text(out.strip().splitlines()[0] + "\n", encoding="utf-8")
            saved.append(p)

    for p in saved:
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass
    if saved:
        print("백업 완료:")
        for p in saved:
            print("  ", p)
    else:
        print("백업할 Claude 토큰을 찾지 못했어요 (환경변수·자격 증명 파일 모두 없음).")
    if env_tok:
        print()
        print("주의: CLAUDE_CODE_OAUTH_TOKEN 환경변수가 남아 있으면 claude 가 그 토큰을 먼저 씁니다.")
        print("      README 의 순서대로 환경변수를 지운 뒤 `claude auth login` 을 실행하세요.")


# ───────────────────────── Gemini (Antigravity CLI) ─────────────────────────
# `agy usage` 는 모델 그룹마다 주간 한도와 5시간 한도의 '남은' 양을 보여줍니다.
# 남은 % 를 사용 % (100 - 남은) 로 바꾸고, 그룹 중 가장 많이 쓴 값을 씁니다.

WEEK_RE = re.compile(r"week|weekly|7\s*d|7-day|seven|주간", re.I)
FIVE_RE = re.compile(r"5\s*h|5-hour|five|hour|5시간", re.I)


def _window_of(text):
    if WEEK_RE.search(text):
        return "week"
    if FIVE_RE.search(text):
        return "five"
    return None


def _walk(obj):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from _walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk(v)


def _remaining_pct(d):
    """dict 안에서 '남은 %' 를 찾습니다."""
    for k, v in d.items():
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            if isinstance(v, str) and re.fullmatch(r"\s*\d+(\.\d+)?\s*%\s*", v) and re.search(r"remain|left|남은", k, re.I):
                return float(v.strip().rstrip("%"))
            continue
        kl = k.lower()
        if re.search(r"remain|left", kl):
            if "fraction" in kl or (v <= 1 and "percent" not in kl and "pct" not in kl):
                return v * 100
            if "percent" in kl or "pct" in kl:
                return v
        if re.search(r"used|utilization|usage", kl) and ("percent" in kl or "pct" in kl or kl == "utilization"):
            return 100 - v
    return None


def _reset_of(d):
    for k, v in d.items():
        if re.search(r"reset", k, re.I) and isinstance(v, (str, int, float)):
            return v
    return None


def parse_agy_json(obj):
    best = {"week": None, "five": None}
    for d in _walk(obj):
        rem = _remaining_pct(d)
        if rem is None:
            continue
        text = " ".join(f"{k} {v}" for k, v in d.items() if isinstance(v, str)) + " " + " ".join(d.keys())
        w = _window_of(text)
        if not w:
            continue
        used = 100 - rem
        if best[w] is None or used > best[w][0]:
            best[w] = (used, _reset_of(d))
    return best


def parse_agy_text(text):
    best = {"week": None, "five": None}
    for line in text.splitlines():
        m = re.search(r"(\d+(?:\.\d+)?)\s*%", line)
        if not m:
            continue
        w = _window_of(line)
        if not w:
            continue
        val = float(m.group(1))
        used = val if re.search(r"used|사용", line, re.I) and not re.search(r"left|remain|남", line, re.I) else 100 - val
        if best[w] is None or used > best[w][0]:
            best[w] = (used, None)
    return best


def collect_gemini(cfg):
    name = cfg.get("name", "Gemini")
    cmd = cfg.get("command") or "agy"
    if not shutil.which(cmd):
        return card("gemini", name, "setup", message="agy 설치 필요")

    best = None
    for args in (["usage", "--json"], ["usage", "--output-format", "json"]):
        code, out = run([cmd] + args, timeout=90)
        if code == 0:
            s = out[out.find("{") if "{" in out else 0:]
            for cand in (out.strip(), s.strip()):
                try:
                    best = parse_agy_json(json.loads(cand))
                    break
                except ValueError:
                    continue
            if best and (best["week"] or best["five"]):
                break
    if not best or not (best["week"] or best["five"]):
        code, out = run([cmd, "usage"], timeout=90)
        if code is None or code != 0:
            low = out.lower()
            if "api key" in low:
                return card("gemini", name, "setup", message="계정 로그인 필요")
            if "login" in low or "auth" in low:
                return card("gemini", name, "setup", message="agy 로그인 필요")
            return card("gemini", name, "error", message="agy usage 실패")
        best = parse_agy_text(out)
    if not (best["week"] or best["five"]):
        return card("gemini", name, "error", message="agy 출력 해석 실패")

    def mk(label, v):
        return ring(label, v[0], v[1]) if v else ring(label, None)

    return card("gemini", name, outer=mk("주", best["week"]), inner=mk("5h", best["five"]))


# ───────────────────────── ChatGPT (Codex CLI 기록) ─────────────────────────
# ChatGPT 요금제 한도는 공개 API 가 없습니다. Codex CLI(ChatGPT 계정 로그인)가 응답마다
# 세션 기록(~/.codex/sessions/…/*.jsonl)에 남기는 rate_limits 를 읽습니다.
#   "rate_limits": {"primary": {"used_percent": 12.0, "window_minutes": 300, "resets_at": …},
#                   "secondary": {"used_percent": 30.0, "window_minutes": 10080, …}}
# Codex 를 마지막으로 쓴 때의 값이므로, 초기화 시각이 지났으면 0% 로 봅니다.

def _codex_limits(obj):
    """기록 한 줄(dict)에서 [(창 길이 분, 사용 %, 초기화 epoch 또는 None, 키 이름)]."""
    out = []
    base_ts = None
    ts = obj.get("timestamp") if isinstance(obj, dict) else None
    if isinstance(ts, str):
        try:
            base_ts = dt.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
        except ValueError:
            base_ts = None

    def walk(o, key=""):
        if isinstance(o, dict):
            if "used_percent" in o:
                win = o.get("window_minutes")
                reset = o.get("resets_at")
                if isinstance(reset, str):
                    try:
                        reset = dt.datetime.fromisoformat(reset.replace("Z", "+00:00")).timestamp()
                    except ValueError:
                        reset = None
                if reset is None and o.get("resets_in_seconds") is not None and base_ts:
                    reset = base_ts + float(o["resets_in_seconds"])
                out.append((win, num(o.get("used_percent")), reset, key))
            for k, v in o.items():
                walk(v, k)
        elif isinstance(o, list):
            for v in o:
                walk(v, key)

    walk(obj)
    return out


def collect_chatgpt(cfg):
    name = cfg.get("name", "ChatGPT")
    home = Path(os.path.expanduser(cfg.get("codex_home") or os.environ.get("CODEX_HOME") or "~/.codex"))
    sessions = home / "sessions"
    if not sessions.exists():
        return card("chatgpt", name, "setup", message="Codex 로그인 필요")
    files = sorted(sessions.rglob("*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)[:10]
    for f in files:
        try:
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for ln in reversed(lines):
            if "used_percent" not in ln:
                continue
            try:
                limits = _codex_limits(json.loads(ln))
            except ValueError:
                continue
            if not limits:
                continue
            now = dt.datetime.now().timestamp()
            five = week = None
            for win, pct, reset, key in limits:
                if pct is None:
                    continue
                if reset and reset < now:  # 이미 초기화됨
                    pct, reset = 0.0, None
                r = ring("5h", pct, dt.datetime.fromtimestamp(reset, KST).isoformat() if reset else None)
                if (win and win <= 360) or (not win and key == "primary"):
                    five = r
                elif (win and win >= 1440) or (not win and key == "secondary"):
                    week = dict(r, label="주")
            if five or week:
                return card("chatgpt", name, outer=week, inner=five)
    return card("chatgpt", name, "setup", message="Codex 한 번 사용 필요")


# ───────────────────────── 기타 서비스 (설정형) ─────────────────────────
# 두 서비스는 config.json 에 적은 방법(명령 실행 또는 HTTP 요청)으로 JSON 을 받아
# 'fields' 에 적은 경로로 값을 꺼냅니다. 경로는 점으로 구분 (예: "data.daily.used").

def get_path(obj, path):
    if not path:
        return None
    cur = obj
    for part in str(path).split("."):
        if isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return None
        elif isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
        if cur is None:
            return None
    return cur


def num(v):
    if v is None:
        return None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    m = re.search(r"-?\d[\d,]*(?:\.\d+)?", str(v))
    return float(m.group(0).replace(",", "")) if m else None


def ring_from_fields(data, f, prefix, label):
    """pct / used+limit / remaining+limit / remaining_pct 중 있는 것으로 사용 % 계산."""
    if not any(k.startswith(prefix + "_") for k in f):
        return None
    pct = num(get_path(data, f.get(prefix + "_pct")))
    if pct is not None and f.get(prefix + "_pct_is_fraction"):
        pct *= 100
    if pct is None:
        rp = num(get_path(data, f.get(prefix + "_remaining_pct")))
        if rp is not None:
            pct = 100 - rp
    limit = num(get_path(data, f.get(prefix + "_limit")))
    if pct is None and limit:
        used = num(get_path(data, f.get(prefix + "_used")))
        if used is None:
            rem = num(get_path(data, f.get(prefix + "_remaining")))
            used = None if rem is None else limit - rem
        if used is not None:
            pct = used / limit * 100
    reset = get_path(data, f.get(prefix + "_reset"))
    return ring(label, pct, reset)


def short_num(v):
    v = num(v)
    if v is None:
        return None
    if abs(v) >= 1e8:
        return f"{v / 1e8:.1f}억".replace(".0억", "억")
    if abs(v) >= 1e4:
        return f"{v / 1e4:.1f}만".replace(".0만", "만")
    if abs(v) >= 1e3:
        return f"{v / 1e3:.1f}천".replace(".0천", "천")
    return f"{v:g}"


def fetch_source(src):
    kind = src.get("type")
    if kind == "command":
        cmd = src.get("command")
        if isinstance(cmd, str):
            cmd = cmd.split()
        code, out = run(cmd, timeout=src.get("timeout", 60))
        if code is None:
            raise RuntimeError(f"{cmd[0]} 없음")
        if code != 0:
            raise RuntimeError("명령 실패")
        s = out[out.find("{"):] if "{" in out else out
        return json.loads(s)
    if kind == "http":
        headers = {"User-Agent": "usage-widget/1.0", "Accept": "application/json"}
        for k, v in (src.get("headers") or {}).items():
            # "env:변수이름" 이면 환경변수에서 읽어 비밀값을 설정 파일에 두지 않습니다.
            headers[k] = expand_env(v)
        body = src.get("body")
        req = urllib.request.Request(
            src["url"],
            data=json.dumps(body).encode() if body is not None else None,
            headers=headers,
            method=src.get("method", "POST" if body is not None else "GET"),
        )
        with urllib.request.urlopen(req, timeout=src.get("timeout", 20)) as r:
            return json.loads(r.read().decode("utf-8"))
    if kind == "file":
        return json.loads(Path(os.path.expanduser(src["path"])).read_text(encoding="utf-8"))
    raise RuntimeError("source.type 미설정")


def collect_custom(cid, cfg):
    name = cfg.get("name", cid)
    src = cfg.get("source") or {}
    if not src.get("type"):
        return card(cid, name, "setup", message="config 입력")
    try:
        data = fetch_source(src)
    except urllib.error.HTTPError as e:
        return card(cid, name, "setup" if e.code in (401, 403) else "error",
                    message="로그인 필요" if e.code in (401, 403) else f"HTTP {e.code}")
    except Exception as e:
        return card(cid, name, "error", message=str(e)[:30] or type(e).__name__)

    f = cfg.get("fields") or {}
    labels = cfg.get("labels") or {}
    outer = ring_from_fields(data, f, "outer", labels.get("outer", "주"))
    inner = ring_from_fields(data, f, "inner", labels.get("inner", "5h"))
    extra = None
    ev = get_path(data, f.get("extra"))
    if ev is not None:
        extra = (cfg.get("extra_format") or "{v}").replace("{v}", short_num(ev) or str(ev))
    if not outer and not inner:
        return card(cid, name, "error", message="fields 설정 확인")
    return card(cid, name, outer=outer, inner=inner, extra=extra)


# ───────────────────────── 비서실 채팅방 usage 채널 ─────────────────────────
# 인절미가 1시간마다 usage 채널에 올리는 줄을 읽습니다 (예전엔 Slack #ai사용량).
#   AIUSAGE muse {"weekly_pct":38,"resets_at":"2026-12-25T17:22:00+09:00"}
#   AIUSAGE gemini {"five_hour_pct":4,"five_hour_resets_at":"…","weekly_pct":5,"weekly_resets_at":"…"}
# config.json 의 "chat" 에 usage 채널 글을 돌려주는 주소를 적습니다. 응답이 JSON 이든
# HTML·글자든 본문 안의 AIUSAGE 줄을 모두 찾아 서비스마다 가장 최근 값 하나를 씁니다.

AIUSAGE_RE = re.compile(r"AIUSAGE\s+([A-Za-z0-9_-]+)\s+(\{[^{}]*\})")
_chat_cache = {}


# 문장 형식도 읽습니다 (12/21 21시부터 이렇게도 올라옴):
#   인절미: 주간 42 % 사용, 초기화 12월 25일 17:22
#   Gemini: 5시간 0 % 사용(초기화 12월 22일 2:47), 주간 6 % 사용(초기화 12월 26일 19:47)
PROSE_NAMES = {"인절미": "muse", "muse": "muse", "뮤즈": "muse", "gemini": "gemini", "제미나이": "gemini",
               "claude": "claude", "클로드": "claude", "피클": "pickle", "pickle": "pickle",
               "chatgpt": "chatgpt", "챗지피티": "chatgpt", "codex": "chatgpt", "코덱스": "chatgpt"}
PROSE_LINE_RE = re.compile(r"^\s*([^\s:：]+)\s*[:：](.+)$", re.M)
PROSE_PART_RE = re.compile(
    r"(주간|5\s*시간|일일|하루)\s*(\d+(?:\.\d+)?)\s*%\s*사용"
    r"(?:\s*[,(（]?\s*초기화\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일\s*(\d{1,2}):(\d{2}))?")


def _kst_iso(mon, day, hh, mm):
    now = dt.datetime.now(KST)
    year = now.year + (1 if int(mon) < now.month - 6 else 0)  # 12월에 쓴 '1월'은 다음 해
    try:
        return dt.datetime(year, int(mon), int(day), int(hh), int(mm), tzinfo=KST).isoformat()
    except ValueError:
        return None


def parse_prose(text):
    out = {}
    for m in PROSE_LINE_RE.finditer(text):
        sid = PROSE_NAMES.get(m.group(1).strip().lower()) or PROSE_NAMES.get(m.group(1).strip())
        if not sid:
            continue
        d = {}
        for p in PROSE_PART_RE.finditer(m.group(2)):
            kind = p.group(1).replace(" ", "")
            key = {"주간": "weekly", "5시간": "five_hour", "일일": "daily", "하루": "daily"}[kind]
            d[key + "_pct"] = float(p.group(2))
            if p.group(3):
                d[key + "_resets_at"] = _kst_iso(*p.group(3, 4, 5, 6))
        if d:
            out.setdefault(sid, d)
    return out


def parse_chat_text(text):
    """글 하나(또는 응답 전체)에서 {서비스: 값}. AIUSAGE 줄이 있으면 그걸, 없으면 문장 형식."""
    text = text.replace('\\"', '"').replace("&quot;", '"').replace("\\n", "\n")
    found = {}
    for m in AIUSAGE_RE.finditer(text):
        try:
            found.setdefault(m.group(1).lower(), json.loads(m.group(2)))
        except ValueError:
            continue
    for sid, d in parse_prose(text).items():
        found.setdefault(sid, d)
    return found


def chat_usage(cfg):
    """{서비스id: dict} — 채팅방에서 읽은 서비스별 가장 최근 값. 설정이 없으면 {}."""
    if "v" in _chat_cache:
        return _chat_cache["v"]
    chat = cfg.get("chat") or {}
    found = {}
    if chat.get("url"):
        headers = {"User-Agent": "usage-widget/1.0", "Accept": "application/json, text/plain, */*"}
        for k, v in (chat.get("headers") or {}).items():
            headers[k] = expand_env(v)
        req = urllib.request.Request(chat["url"], headers=headers)
        with urllib.request.urlopen(req, timeout=chat.get("timeout", 20)) as r:
            raw = r.read().decode("utf-8", errors="replace")
        # 채팅앱 /api/threads 응답이면 글(body)마다 나눠 읽어 최근 글이 이기게 합니다.
        bodies = None
        try:
            items = json.loads(raw).get("items")
            if isinstance(items, list):
                # authors 가 있으면 그 작성자 글만 읽음 (안내 글의 예시 숫자를 값으로 읽지 않게)
                who = {str(x).lower() for x in (chat.get("authors") or [])}
                bodies = [(str(i.get("body", "")), i.get("created_at")) for i in items
                          if isinstance(i, dict) and (not who or str(i.get("author", "")).lower() in who)]
        except (ValueError, AttributeError):
            pass
        if bodies is None:
            bodies = [(raw, None)]
        if chat.get("order", "newest_first") != "newest_first":
            bodies.reverse()
        for b, at in bodies:  # 앞에 있는 것이 가장 최근
            for sid, d in parse_chat_text(b).items():
                if at and sid not in found:
                    d = dict(d, _reported=at)
                found.setdefault(sid, d)
    _chat_cache["v"] = found
    return found


def card_from_aiusage(cid, name, d, labels=None, extra_format=None):
    labels = labels or {}
    outer = inner = None
    if d.get("weekly_pct") is not None:
        outer = ring(labels.get("outer", "주"), d["weekly_pct"], d.get("weekly_resets_at") or d.get("resets_at"))
    elif d.get("daily_pct") is not None:
        outer = ring(labels.get("outer", "일"), d["daily_pct"], d.get("daily_resets_at") or d.get("resets_at"))
    if d.get("five_hour_pct") is not None:
        inner = ring(labels.get("inner", "5h"), d["five_hour_pct"], d.get("five_hour_resets_at"))
    extra = None
    for k in ("extra_tokens", "extra_remaining", "remaining", "daily_remaining"):
        if d.get(k) is not None:
            extra = (extra_format or "{v}").replace("{v}", short_num(d[k]) or str(d[k]))
            break
    if not outer and not inner:
        return None
    c = card(cid, name, outer=outer, inner=inner, extra=extra)
    if d.get("_reported"):
        c["reported"] = d["_reported"]  # 채팅방에 그 글이 올라온 시각
    return c


# ───────────────────────── 업로드 ─────────────────────────

def _merge(order, collected, old):
    """이번에 확인한 서비스는 새 값, 나머지(다른 곳에서 확인하는 서비스)는 올라가 있던 값 유지."""
    old_by = {c.get("id"): c for c in (old or {}).get("services", []) if isinstance(c, dict)}
    out = []
    for cid in order:
        if cid in collected:
            out.append(collected[cid])
        elif cid in old_by:
            out.append(old_by[cid])
        else:
            out.append(card(cid, cid, "setup", message="데이터 없음"))
    return out


def publish(cfg, order, collected):
    """usage-data 브랜치의 usage.json 과 합쳐서 올립니다. PC·GitHub Actions 가 서로 덮어쓰지 않게."""
    pub = cfg.get("publish") or {}
    if pub.get("mode") != "git":
        payload = {"updated": now_iso(), "interval_min": 30, "services": _merge(order, collected, None)}
        OUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return "업로드 안 함 (publish.mode)"
    remote = expand_env(pub["remote"])
    branch = pub.get("branch", "usage-data")
    work = HERE / ".publish"
    g = ["git", "-C", str(work), "-c", "user.name=usage-widget", "-c", "user.email=usage-widget@localhost"]
    last = ""
    for attempt in range(2):  # 동시에 올리다 밀리면 한 번 다시
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir()
        run(["git", "init", "-q", str(work)])
        old, old_sha = None, ""
        code, _ = run(g + ["fetch", "-q", "--depth", "1", remote, branch], timeout=120)
        if code == 0:
            _, old_sha = run(g + ["rev-parse", "FETCH_HEAD"])
            old_sha = old_sha.strip().splitlines()[0] if old_sha.strip() else ""
            c2, txt = run(g + ["show", "FETCH_HEAD:usage.json"])
            if c2 == 0:
                try:
                    old = json.loads(txt)
                except ValueError:
                    old = None
        payload = {"updated": now_iso(), "interval_min": 30, "services": _merge(order, collected, old)}
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        OUT_PATH.write_text(text, encoding="utf-8")
        (work / "usage.json").write_text(text, encoding="utf-8")
        steps = [
            g + ["checkout", "-q", "--orphan", branch],
            g + ["add", "usage.json"],
            g + ["commit", "-q", "-m", "usage " + now_iso()],
            # 브랜치에는 늘 커밋 하나만 남깁니다 (기록이 쌓이지 않음).
            g + ["push", "-q", f"--force-with-lease={branch}:{old_sha}", remote, f"HEAD:refs/heads/{branch}"],
        ]
        ok = True
        for st in steps:
            code, out = run(st, timeout=120)
            if code != 0:
                ok, last = False, out.strip()[-200:]
                break
        if ok:
            shutil.rmtree(work, ignore_errors=True)
            return "업로드 완료"
    return "업로드 실패: " + last


# ───────────────────────── 자동 실행 등록 ─────────────────────────

def install():
    py = sys.executable
    script = str(Path(__file__).resolve())
    if platform.system() == "Windows":
        pyw = Path(py).with_name("pythonw.exe")
        exe = str(pyw if pyw.exists() else py)
        cmd = ["schtasks", "/Create", "/F", "/SC", "MINUTE", "/MO", "30", "/TN", TASK_NAME,
               "/TR", f'"{exe}" "{script}"']
        code, out = run(cmd)
        print(out.strip() or ("등록 완료" if code == 0 else "등록 실패"))
    else:
        line = f'*/30 * * * * cd "{HERE}" && "{py}" "{script}" >> "{HERE}/collect.log" 2>&1  # {TASK_NAME}'
        code, cur = run(["crontab", "-l"])
        lines = [l for l in (cur.splitlines() if code == 0 else []) if TASK_NAME not in l]
        lines.append(line)
        p = subprocess.run(["crontab", "-"], input="\n".join(lines) + "\n", text=True)
        print("cron 등록 완료" if p.returncode == 0 else "cron 등록 실패")
    print("30분마다 자동으로 사용량을 확인해요. 지금 한 번 실행합니다...")
    main([])


def uninstall():
    if platform.system() == "Windows":
        code, out = run(["schtasks", "/Delete", "/F", "/TN", TASK_NAME])
        print(out.strip())
    else:
        code, cur = run(["crontab", "-l"])
        lines = [l for l in (cur.splitlines() if code == 0 else []) if TASK_NAME not in l]
        subprocess.run(["crontab", "-"], input="\n".join(lines) + "\n", text=True)
        print("cron 해제 완료")


# ───────────────────────── main ─────────────────────────

def main(argv):
    if argv[:1] == ["backup-claude"]:
        return backup_claude()
    if argv[:1] == ["install"]:
        return install()
    if argv[:1] == ["uninstall"]:
        return uninstall()

    cfg = load_config()
    svc = cfg.get("services", {})
    order = cfg.get("order", ["muse", "claude", "gemini", "chatgpt"])
    # "collect": 이 실행에서 확인할 서비스. 나머지는 올라가 있던 값을 그대로 둡니다.
    mine = [c for c in (cfg.get("collect") or order) if c in order]
    cards = []
    try:
        from_chat = chat_usage(cfg)
    except Exception as e:  # 채팅방을 못 읽어도 다른 방법으로 계속
        print("채팅방 읽기 실패:", type(e).__name__, e)
        from_chat = {}
    for cid in mine:
        c = svc.get(cid, {})
        try:
            chat_id = c.get("chat_id", "muse" if cid == "muse" else cid)
            got = None
            if c.get("source", {}).get("type") == "chat" or (cid in ("muse", "gemini") and chat_id in from_chat):
                d = from_chat.get(chat_id)
                got = d and card_from_aiusage(cid, c.get("name", cid), d, c.get("labels"), c.get("extra_format"))
            if got:
                cards.append(got)
            elif c.get("source", {}).get("type") == "chat":
                if c.get("keep_if_missing"):
                    continue  # 채팅방에 아직 없으면 올라가 있던 값(PC 등)을 그대로 둠
                cards.append(card(cid, c.get("name", cid), "setup", message="채팅방 값 없음"))
            elif cid == "claude":
                cards.append(collect_claude(c))
            elif cid == "gemini":
                cards.append(collect_gemini(c))
            elif cid == "chatgpt":
                cards.append(collect_chatgpt(c))
            else:
                cards.append(collect_custom(cid, c))
        except Exception as e:  # 한 서비스가 실패해도 나머지는 표시
            cards.append(card(cid, c.get("name", cid), "error", message=type(e).__name__))

    stamp = now_iso()
    for c in cards:
        c["checked"] = stamp
    collected = {c["id"]: c for c in cards}
    for c in cards:
        o = (c.get("outer") or {}).get("pct")
        i = (c.get("inner") or {}).get("pct")
        print(f"{c['name']:8} {c['status']:5} 바깥={o} 안쪽={i} {c.get('extra') or ''} {c.get('message') or ''}")
    if "--no-push" in argv:
        payload = {"updated": stamp, "interval_min": 30, "services": _merge(order, collected, None)}
        OUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        result = publish(cfg, order, collected)
        print(result)
        if result.startswith("업로드 실패"):
            sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1:])
