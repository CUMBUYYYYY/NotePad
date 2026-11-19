# Развёртывание Notepad в локальной сети

Проект запускается из папки `fastapi_project` через Uvicorn с HTTPS.

## Структура сервера

```text
Notepad/
├── .env
├── .venv/
├── calendar.db
├── uploads/
└── fastapi_project/
```

Не добавляйте `.env`, `calendar.db`, `uploads/`, `certs/` и приватные ключи в Git.

## Установка на новой машине

Из корневой папки проекта выполните:

```powershell
py -m venv .venv
& ".\.venv\Scripts\Activate.ps1"
python -m pip install --upgrade pip
pip install -r .\fastapi_project\requirements.txt
```

Перенесите на сервер отдельно:

- `.env`;
- `calendar.db`;
- папку `uploads/`.

Если используется новая база, приложение создаст таблицы при запуске. Для сохранения существующих событий и пользователей перенесите текущую `calendar.db`.

## HTTPS-сертификат

Сертификаты не хранятся в репозитории. Создайте их в папке `fastapi_project`:

```powershell
cd .\fastapi_project
$ip = (Get-NetIPAddress -AddressFamily IPv4 |
  Where-Object {
    $_.IPAddress -notlike "127.*" -and
    $_.IPAddress -notlike "169.254.*"
  } |
  Select-Object -First 1 -ExpandProperty IPAddress)

& "..\.venv\Scripts\python.exe" generate_local_cert.py $ip
```

Будут созданы:

```text
fastapi_project/certs/notepad-cert.pem
fastapi_project/certs/notepad-key.pem
```

## Настройки `.env`

Для HTTPS должно быть включено:

```env
SESSION_COOKIE_SECURE=true
```

Перед production замените `APP_SECRET_KEY` на длинное случайное значение. Telegram настраивается через профиль или переменные `TELEGRAM_BOT_TOKEN` и `TELEGRAM_CHAT_ID`.

## Запуск

```powershell
cd .\fastapi_project
.\run_https.ps1
```

Сайт будет доступен по адресу:

```text
https://IP-АДРЕС-СЕРВЕРА:8443
```

Например:

```text
https://192.168.31.244:8443
```

Самоподписанный сертификат вызовет предупреждение браузера. Это ожидаемо для локальной сети.

## Остановка

В окне PowerShell, где запущен сервер:

```text
Ctrl+C
```

Если процесс был запущен в фоне:

```powershell
Get-CimInstance Win32_Process |
  Where-Object { $_.CommandLine -like "*uvicorn*main:app*" } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
```

## Firewall Windows

Для доступа из частной локальной сети разрешите порт:

```powershell
New-NetFirewallRule `
  -DisplayName "Notepad HTTPS" `
  -Direction Inbound `
  -Protocol TCP `
  -LocalPort 8443 `
  -Action Allow `
  -Profile Private
```

Не открывайте порт в публичный профиль и не настраивайте проброс порта из интернета.
