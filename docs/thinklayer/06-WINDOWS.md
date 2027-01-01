# Windows 노트북 설치

2027-01-01 · 사용자의 Windows 노트북에서 설치하며 막힌 곳을 반영했다. 확인한 범위는 [검증 현황](04-REVIEW.md)에 있다.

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
git clone https://github.com/navv6/thinklayer
cd thinklayer\engine
"THINKLAYER_DB_PASSWORD=$([guid]::NewGuid().ToString('N'))" | Set-Content .env -Encoding ascii
Add-Content .env "THINKLAYER_DB_PORT=15432" -Encoding ascii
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
$env:THINKLAYER_DATABASE_URL = "postgresql://thinklayer:$pw@127.0.0.1:15432/thinklayer"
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
$env:THINKLAYER_DATABASE_URL = "postgresql://thinklayer:$pw@127.0.0.1:15432/thinklayer"
thinklayer studio
```

출력된 링크를 브라우저에서 연다. 끝낼 때는 `Ctrl+C`를 누른다.

## 막혔을 때

| 증상 | 할 일 |
|---|---|
| `docker`를 찾지 못함 | Docker Desktop 설치 후 재부팅하고, 앱이 켜진 상태에서 새 창으로 실행 |
| `ports are not available` | 다른 프로그램이나 Windows가 쓰는 포트다. `.env`의 `THINKLAYER_DB_PORT`와 접속 주소의 포트를 같은 번호로 바꾼다. 기본 5432가 막힌 사례가 있어 여기서는 15432를 쓴다 |
| `thinklayer`를 찾지 못함 | 새 창을 연다. 지금 창에서 쓰려면 `$env:PATH = "$HOME\.local\bin;$env:PATH"`. Orca도 완전히 종료한 뒤 다시 연다 |

## 새 버전 받기

```powershell
cd $HOME\thinklayer
git switch main
git pull
cd studio
npm.cmd ci
npm.cmd run build
cd ..\engine
uv tool install --force --reinstall .
```

`migrations/`에 새 파일이 있으면 3절의 앞 세 줄을 실행한 뒤 `thinklayer db migrate`를 실행한다.

실행 중인 MCP가 설치 폴더를 사용하면 Windows에서 `Scripts` 삭제가 거부되어 설치가 중단될 수 있다. 기존 uv 도구의 Python이 남아 있으면 `engine`에서 같은 환경에 다시 설치한다. 이미 실행 중인 서버는 다음 시작부터 새 코드를 읽는다.

```powershell
$toolPython = Join-Path (uv tool dir) 'thinklayer\Scripts\python.exe'
uv pip install --python $toolPython .
uv pip check --python $toolPython
uv tool list
thinklayer studio --help
```

## 주의

- `THINKLAYER_DATABASE_URL`을 Windows 환경 변수에 영구 저장하거나 Orca에 넣지 않는다.
- `.env`에는 관리자 비밀번호가 있다. 에이전트가 이 파일을 읽으면 승인 규칙을 우회할 수 있으므로 읽게 하지 않는다.
- `docker compose down -v`는 모든 기록을 지운다.
