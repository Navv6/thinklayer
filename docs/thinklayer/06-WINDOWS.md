# Windows 노트북 설치

2027-01-01 · 실제 Windows에서는 아직 실행하지 않았다. 결과를 확인하면 [검증 현황](04-REVIEW.md)에 적는다.

명령은 에이전트 채팅이 아닌 일반 PowerShell 창에서 실행한다. DB와 Orca는 이 노트북 한 대에만 둔다.

## 1. 프로그램 설치

```powershell
winget install -e --id Git.Git
winget install -e --id astral-sh.uv
winget install -e --id OpenJS.NodeJS.LTS
winget install -e --id Docker.DockerDesktop
winget install -e --id Anthropic.ClaudeCode
Invoke-WebRequest https://github.com/stablyai/orca/releases/latest/download/orca-windows-setup.exe -OutFile "$HOME\Downloads\orca-windows-setup.exe"
Start-Process "$HOME\Downloads\orca-windows-setup.exe"
```

재부팅하고 Docker Desktop을 연다. **Settings → General**에서 로그인할 때 시작하도록 켠다. 새 PowerShell 창에서 이어 간다.

```powershell
npm.cmd install -g @openai/codex
powercfg /change standby-timeout-ac 0
powercfg /setacvalueindex SCHEME_CURRENT SUB_BUTTONS LIDACTION 0
powercfg /setactive SCHEME_CURRENT
```

`powercfg` 세 줄은 전원을 연결했을 때 절전과 덮개 닫힘으로 잠들지 않게 한다. 덮개를 닫고 오래 켜 두면 발열을 확인한다.

## 2. ThinkLayer 설치

첫 부분은 DB 비밀번호를 만들므로 **한 번만** 실행한다.

```powershell
cd $HOME
git clone -b claude/peaceful-cerf-6dpr74 https://github.com/navv6/thinklayer
cd thinklayer\engine
"THINKLAYER_DB_PASSWORD=$([guid]::NewGuid().ToString('N'))" | Set-Content .env -Encoding ascii
docker compose up -d --wait
```

```powershell
cd $HOME\thinklayer\studio
npm.cmd ci
npm.cmd run build
cd ..\engine
uv tool install --force --reinstall .
uv tool update-shell
```

창을 새로 열고 실행한다.

```powershell
cd $HOME\thinklayer\engine
$pw = (Get-Content .env | Select-String '^THINKLAYER_DB_PASSWORD=').Line.Split('=', 2)[1]
$env:THINKLAYER_DATABASE_URL = "postgresql://thinklayer:$pw@127.0.0.1:5432/thinklayer"
thinklayer db migrate
thinklayer workspace add navv6 --name "NAVV6" --kind internal
thinklayer project add thinklayer --name "ThinkLayer" --kind infra
thinklayer db agent-login
```

마지막 명령이 출력한 `host=`로 시작하는 한 줄 전체를 복사한다. [Orca 연결](03-ORCA.md)의 `THINKLAYER_AGENT_URL`에 넣는다. 다시 실행하면 이전 값은 못 쓴다.

## 3. Studio 열기

```powershell
cd $HOME\thinklayer\engine
$pw = (Get-Content .env | Select-String '^THINKLAYER_DB_PASSWORD=').Line.Split('=', 2)[1]
$env:THINKLAYER_DATABASE_URL = "postgresql://thinklayer:$pw@127.0.0.1:5432/thinklayer"
thinklayer studio
```

출력된 링크를 브라우저에서 연다. 끝낼 때는 `Ctrl+C`를 누른다.

## 주의

- `THINKLAYER_DATABASE_URL`을 Windows 환경 변수에 영구 저장하거나 Orca에 넣지 않는다.
- `.env`에는 관리자 비밀번호가 있다. 에이전트가 이 파일을 읽으면 승인 규칙을 우회할 수 있으므로 읽게 하지 않는다.
- `docker compose down -v`는 모든 기록을 지운다.
