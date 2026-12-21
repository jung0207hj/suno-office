# AI 사용량 홈화면 위젯 (Muse · Claude · Gemini · ChatGPT)

```
 GitHub Actions (30분마다, PC 없이) ── Muse·Gemini: 채팅방 usage 채널 ──┐
                                                                     ├─▶ usage-data 브랜치 usage.json ──▶ widget.html (휴대폰)
 PC collect.py (30분마다) ─────────── Claude·ChatGPT ───────────────────┘
```

두 곳이 각자 맡은 칸만 고치고 나머지 칸은 그대로 둡니다(`collect` 설정). PC가 꺼져도 Muse·Gemini는 계속 갱신되고,
2시간 넘게 새 값이 없는 칸에만 `⚠ 09:00 값`처럼 마지막 확인 시각이 뜹니다.

- **바깥 링**: 주간 한도 · **안쪽 링**: 5시간 한도 · **가운데 숫자**: 둘 중 더 많이 쓴 쪽 %
- 90% 이상이면 링과 숫자가 빨간색이 됩니다.
- 아래 상세 글씨는 한 줄에 한 항목씩(`주 41%` / `5h 78%` / `↻ 2시간 후`) 나오고, 칸보다 길면 `…`로 잘려서 서로 겹치지 않습니다.
- PC 수집기와 위젯 둘 다 30분마다 다시 확인합니다. 75분 넘게 새 값이 없으면 아래에 `⚠ 갱신 없음 · PC 확인`이 뜹니다.

위젯 주소: `https://jung0207hj.github.io/suno-office/widget.html`
(`widget.html`이 main 브랜치에 들어간 뒤부터 열립니다.)

| 주소 뒤에 붙이기 | 효과 |
|---|---|
| `?demo=1` | 예시 숫자로 모양만 미리보기 |
| `?bg=none` | 배경 투명 (배경화면 위에 바로 링만) |

> 저장소가 공개라서 `usage-data` 브랜치의 사용량 숫자(%)는 누구나 볼 수 있습니다. 토큰·비밀번호는 올라가지 않습니다.

---

## 1. PC 준비

파이썬 3.8 이상만 있으면 됩니다(추가 설치 없음). 이 폴더를 PC에 받아 두세요.

```bash
git clone https://github.com/jung0207hj/suno-office.git
cd suno-office/usage-widget
cp config.example.json config.json      # Windows: copy config.example.json config.json
```

`config.json`은 `.gitignore`에 들어 있어서 올라가지 않습니다.
업로드(`git push`)는 PC에 이미 로그인된 GitHub 계정으로 합니다.

## 2. Claude: 권한 있는 로그인으로 다시 하기

Settings > Usage의 **5시간 한도·주간 한도 %**는 `user:profile` 권한이 있는 로그인 토큰으로만 조회됩니다.
`claude setup-token`으로 만든 토큰은 이 권한이 없어서 위젯에 `auth login 필요`로 나옵니다.

1. **기존 토큰 먼저 백업**

   ```bash
   python collect.py backup-claude
   ```
   `CLAUDE_CODE_OAUTH_TOKEN` 환경변수와 `~/.claude/.credentials.json`(macOS는 키체인)을 `usage-widget/backup/`에 복사합니다. 이 폴더도 업로드되지 않습니다.

2. **setup-token 환경변수 끄기**: 남아 있으면 claude가 그 토큰을 먼저 씁니다.
   - Windows: `설정 > 시스템 > 정보 > 고급 시스템 설정 > 환경 변수`에서 `CLAUDE_CODE_OAUTH_TOKEN` 삭제 → 터미널을 새로 엽니다.
     (PowerShell: `[Environment]::SetEnvironmentVariable("CLAUDE_CODE_OAUTH_TOKEN",$null,"User")`)
   - macOS/Linux: `~/.zshrc`나 `~/.bashrc`에서 `export CLAUDE_CODE_OAUTH_TOKEN=...` 줄을 지우고 `unset CLAUDE_CODE_OAUTH_TOKEN`

3. **권한 있는 로그인**

   ```bash
   claude auth login
   ```
   브라우저가 열리면 Claude 구독 계정(Pro/Max)으로 승인합니다.

4. 확인: `python collect.py --no-push` → `Claude ok 바깥=.. 안쪽=..`가 나오면 성공입니다.

## 3. (선택) Gemini를 PC에서 직접 확인할 때: Antigravity CLI

```bash
agy usage
```
결과가 나오면 준비 끝입니다. 수집기는 `agy usage --json`을 먼저 시도하고, 안 되면 일반 출력 표를 읽습니다.
모델 그룹마다 **남은 %**가 나오면 `100 − 남은 %`를 사용량으로 바꾸고, 그룹 중 가장 많이 쓴 값을 링에 씁니다.
(API 키로 로그인하면 `agy usage`를 쓸 수 없으니 Google 계정으로 로그인하세요.)

## 4. 비서실 채팅방 usage 채널에서 받기 (Muse · Gemini)

인절미가 1시간마다 usage 채널에 올리는 글을 그대로 읽습니다(Slack #ai사용량은 더 안 씁니다).

```
AIUSAGE muse {"weekly_pct":38,"resets_at":"2026-12-25T17:22:00+09:00"}
AIUSAGE gemini {"five_hour_pct":4,"five_hour_resets_at":"…","weekly_pct":5,"weekly_resets_at":"…"}
```

채팅앱 주소는 이미 들어 있습니다(`config.example.json`).

```jsonc
"chat": {
  "url": "https://bisuh-chat.vercel.app/api/threads?channel=usage&limit=10",   // usage 채널 최근 글 10개
  "headers": { "Authorization": "Bearer env:BISUH_CHAT_TOKEN" },             // 토큰은 환경변수에서 읽음
  "order": "newest_first"
}
```

**토큰 만들기 (한 번만)**: 기존 AI 토큰을 다시 발급하면 그 AI 연결이 끊기므로, 위젯 전용 참여자를 따로 만듭니다.
Supabase 대시보드 → SQL Editor에서 실행하세요.

```sql
insert into public.agents (id, display_name, kind, is_admin)
values ('widget', '사용량 위젯', 'webhook', false)
on conflict (id) do nothing;

with t as (select 'bsk_widget_' || encode(gen_random_bytes(24), 'hex') as token)
update public.agents a
   set token_hash = encode(digest(t.token, 'sha256'), 'hex')
  from t
 where a.id = 'widget'
returning t.token;
```

- 결과의 `token`은 이때 한 번만 보입니다. 채팅에 붙여 넣지 말고 PC 환경변수 `BISUH_CHAT_TOKEN`에 넣으세요.
  - Windows: `setx BISUH_CHAT_TOKEN "bsk_widget_…"` → 터미널 새로 열기
  - macOS/Linux: `~/.zshrc`나 `~/.bashrc`에 `export BISUH_CHAT_TOKEN="bsk_widget_…"`
- 종류를 `webhook`으로 두면 `@all` 지목에 끼지 않습니다. 끄려면 `update public.agents set active = false where id = 'widget';`
- 확인: `python collect.py --no-push` → `Muse ok 바깥=…`, `Gemini ok 바깥=… 안쪽=…`

- 글마다 `AIUSAGE 서비스 {…}` 줄을 읽고, 없으면 문장 형식(`인절미: 주간 42 % 사용, 초기화 12월 25일 17:22` / `Gemini: 5시간 0 % 사용(초기화 …), 주간 6 % 사용(초기화 …)`)을 읽습니다. 서비스마다 가장 최근 글의 값을 씁니다.
- Muse: `weekly_pct` → 바깥 링(주), `resets_at` → 초기화 시각
- Gemini: `weekly_pct` → 바깥 링, `five_hour_pct` → 안쪽 링. **채팅방 값만 씁니다**(PC에서 `agy`를 돌리지 않음). 채팅방에 gemini 줄이 없으면 위젯에 `연결 필요 / 채팅방 값 없음`으로 나옵니다.
  PC에서 직접 확인하고 싶으면 gemini의 `"source"` 줄을 지우면 `agy usage`로 바뀝니다(3번).
- 다른 서비스도 같은 형식(`AIUSAGE chatgpt {"weekly_pct":…, "five_hour_pct":…}`)으로 올라오면 그 서비스의 `"source": {"type": "chat"}`만 바꾸면 됩니다.

### GitHub Actions로 PC 없이 돌리기 (Muse·Gemini)

`.github/workflows/usage-widget.yml`이 30분마다 `config.actions.json`으로 실행합니다. 할 일은 하나입니다.

1. 위에서 만든 위젯 토큰을 GitHub 저장소 **Settings → Secrets and variables → Actions → New repository secret**에 넣기
   - Name: `BISUH_CHAT_TOKEN` / Secret: `bsk_widget_…`
2. (바로 확인) **Actions** 탭 → "AI 사용량 위젯" → **Run workflow**

토큰이 없으면 실행은 경고만 남기고 건너뜁니다. 저장소에 60일 동안 커밋이 없으면 GitHub가 예약 실행을 멈추니, 그때는 Actions 탭에서 다시 켜 주세요.

## 5. ChatGPT: Codex CLI 기록에서 읽기

ChatGPT 요금제 한도는 공개 API가 없어서, **Codex CLI**가 남기는 기록을 읽습니다.
Codex는 ChatGPT 계정으로 로그인해 쓸 때마다 `~/.codex/sessions/…/*.jsonl`에 그 계정의 **5시간 한도·주간 한도 사용 %**를 적습니다.

- 바깥 링: 주간 한도 / 안쪽 링: 5시간 한도
- PC에서 `codex login`으로 ChatGPT 계정 로그인이 되어 있어야 합니다(API 키 로그인은 한도 기록이 없음).
- **Codex를 마지막으로 쓴 때의 값**입니다. 오래 안 쓰면 숫자가 그대로 머물고, 초기화 시각이 지난 한도는 0%로 보입니다.
  최신 값이 필요하면 Codex에서 아무 질문이나 한 번 하면 갱신됩니다.
- Codex 기록 위치가 다르면 `config.json`의 `"chatgpt": {"codex_home": "D:/codex"}`처럼 적거나 환경변수 `CODEX_HOME`을 씁니다.
- 위젯에 `Codex 로그인 필요`: 기록 폴더가 없음 / `Codex 한 번 사용 필요`: 기록은 있는데 한도 줄이 없음

### (참고) 다른 서비스를 붙일 때

명령·HTTP·파일로 JSON을 받는 서비스는 `source`와 `fields`로 붙일 수 있습니다(`collect.py`의 `collect_custom`).
`fields`에는 `outer_pct`·`outer_used`+`outer_limit`·`outer_remaining_pct`·`outer_reset`(안쪽은 `inner_…`)과 `extra`를 점 경로로 적습니다.

## 6. 30분마다 자동 실행

```bash
python collect.py install      # 등록 + 바로 한 번 실행 (PC는 config의 "collect": ["claude", "chatgpt"]만 확인)
python collect.py uninstall    # 해제
```
- Windows: 작업 스케줄러에 `AI사용량위젯` 작업을 30분 간격으로 등록합니다(`pythonw`라 창이 안 뜹니다).
- macOS/Linux: crontab에 `*/30 * * * *` 줄을 추가하고 `collect.log`에 기록합니다.

PC가 꺼져 있으면 위젯은 마지막 값을 보여주고 아래에 갱신 경고를 띄웁니다.
