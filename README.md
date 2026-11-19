Склонируйте приватный репозиторий:

  git clone <URL_РЕПОЗИТОРИЯ> Notepad
  cd Notepad
          
Создайте окружение:

   py -m venv .venv
   & ".\.venv\Scripts\Activate.ps1"
   python -m pip install --upgrade pip
   pip install -r .\fastapi_project\requirements.txt

Создайте HTTPS-сертификат для нового компьютера:
cd .\fastapi_project

$ip = (Get-NetIPAddress -AddressFamily IPv4 |
  Where-Object {
    $_.IPAddress -notlike "127.*" -and
    $_.IPAddress -notlike "169.254.*"
  } |
  Select-Object -First 1 -ExpandProperty IPAddress)

& "..\.venv\Scripts\python.exe" generate_local_cert.py $ip

Разрешите порт HTTPS в Firewall:
New-NetFirewallRule `
  -DisplayName "Notepad HTTPS" `
  -Direction Inbound `
  -Protocol TCP `
  -LocalPort 8443 `
  -Action Allow `
  -Profile Private

  Запустите сервер:
.\run_https.ps1
