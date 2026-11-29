# NotePad: Docker Engine в Debian/WSL

Инструкция для Linux-контейнера с HTTPS на 8443. База и вложения сохраняются в томе `notepad_calendar_data`. Новый том получает пустую базу; существующий том используется повторно. Повторный запуск не очищает данные.

## Подготовка

На Windows установите WSL 2 и Debian, затем Docker Engine с Compose plugin внутри Debian согласно [официальной инструкции Docker](https://docs.docker.com/engine/install/debian/). Docker Desktop для этого варианта не нужен. Открыть Debian из PowerShell:

```powershell
wsl -d Debian
```

В Debian:

```bash
sudo systemctl enable --now docker
sudo docker info
sudo docker compose version
cd /mnt/c/Users/denis/OneDrive/Desktop/Notepad/migration
alias dc='sudo env COMPOSE_DISABLE_ENV_FILE=1 docker compose'
```

Замените путь на свой: диск D доступен как /mnt/d. На обычном Linux используйте путь к папке migration на сервере. Сокращение dc действует до закрытия текущего терминала. Переменная отключает чтение .env интерполятором Compose; приложение само читает подключённый файл, сохраняя символы $ в хеше.

## Получение образа

Если отдельно передан архив:

```bash
sudo docker load -i images.tar
```

Иначе соберите образ из этого репозитория:

```bash
dc build
```

Для сборки нужна соседняя папка ../fastapi_project. Файлы сборки находятся в migration. Архив образа в Git не хранится.

## Настройки и сертификат

До создания администратора и запуска подготовьте:

- migration/.env с собственным APP_SECRET_KEY (случайный, не менее 32 символов), APP_PASSWORD_HASH и SESSION_COOKIE_SECURE=true. Значения-заглушки из [.env.example](../.env.example) нужно заменить.
- Необязательные TELEGRAM_BOT_TOKEN и TELEGRAM_BOT_USERNAME для общего бота.
- migration/fastapi_project/certs/notepad-cert.pem и notepad-key.pem.

Хеш выбранного пароля можно получить внутри загруженного/собранного образа без установки Python на хост:

```bash
sudo docker run --rm -it notepad-calendar:local python -c "from getpass import getpass; from werkzeug.security import generate_password_hash; print(generate_password_hash(getpass('Admin password: ')))"
sudo docker run --rm notepad-calendar:local python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Первая команда выводит хеш, вторая — новый секрет сессий. Сохраните их в .env и не публикуйте вывод. Изменение APP_PASSWORD_HASH не сбрасывает пароль уже существующей учётной записи.

Сертификат для нового сервера создаётся отдельно. Укажите IP компьютера, по которому будет открываться сайт:

```bash
mkdir -p fastapi_project/certs
sudo docker run --rm --user 0 --mount "type=bind,source=$(pwd)/fastapi_project/certs,target=/app/fastapi_project/certs" notepad-calendar:local python generate_local_cert.py 192.168.31.244
```

Команда перезаписывает существующую пару. Для действующей установки без смены адреса её повторять не нужно. Самоподписанный сертификат требует настройки доверия браузера. На Linux UID/GID 10001 контейнера должен иметь право читать настройки и ключ; не делайте ключ общедоступным. Секреты и сертификаты подключаются только при запуске, а не включаются в образ.

## Первый запуск

```bash
dc run --rm --no-deps calendar python /app/docker/bootstrap_admin.py
dc up -d --no-build
dc ps
dc logs --tail=50 calendar
curl -k --retry 10 --retry-all-errors --retry-delay 2 https://localhost:8443/health
```

Ожидаемый ответ: {"status":"healthy"}. Вход: admin и пароль, из которого получен APP_PASSWORD_HASH. При наличии пользователей инициализация ничего не меняет. Первый запрос сразу после up может прийти до готовности HTTPS-сервера.

Открывайте https://localhost:8443. Перед переключением на контейнер остановите прежний сервер с тем же портом и токеном Telegram. Используется один worker.

## Доступ из локальной сети при WSL NAT

В PowerShell от администратора, заменив IP Windows на свой:

```powershell
$notepadWslIp = ((wsl -d Debian -- hostname -I).Trim() -split '\s+')[0]
netsh interface portproxy add v4tov4 listenaddress=192.168.31.244 listenport=8443 connectaddress=$notepadWslIp connectport=8443
New-NetFirewallRule -DisplayName "Notepad LAN 8443" -Direction Inbound -Protocol TCP -LocalPort 8443 -LocalAddress 192.168.31.244 -RemoteAddress LocalSubnet -Action Allow -Profile Any
```

Правило Firewall создаётся один раз. После смены IP WSL повторите первые две команды. С другого устройства в той же сети используйте https://192.168.31.244:8443. Эти команды не настраивают доступ из интернета или проброс на роутере.

## Автозапуск WSL при входе в Windows

Docker должен быть включён через systemctl enable, а контейнер — запущен через up. Создайте задачу из PowerShell под тем пользователем Windows, которому принадлежит Debian:

```powershell
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction -Execute "wsl.exe" -Argument "-d Debian -- sleep infinity"
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName "Notepad WSL" -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force
Start-ScheduledTask -TaskName "Notepad WSL"
```

Задача удерживает WSL работающим после закрытия терминала. Она запускается после входа пользователя, не до экрана входа Windows. Docker запускается службой, контейнер восстанавливается по restart: unless-stopped. Ранее остановленный через stop/down контейнер нужно включить вручную. Переадресация LAN обновляется отдельно при смене IP WSL. Состояние задачи Running ожидаемо: sleep работает постоянно. Для отключения автозапуска:

```powershell
Disable-ScheduledTask -TaskName "Notepad WSL"
```

## Управление и сохранение данных

В Debian из папки migration, после создания сокращения dc:

```bash
dc logs -f --tail=100 calendar
dc restart calendar
dc stop
dc start
dc down
dc up -d --no-build
```

Для обновления из исходников выполните dc up -d --build. Перед изменением .env или сертификатов сохраните защищённую копию; после изменения перезапустите контейнер. Данные в томе сохраняются при пересборке и обычном down. **Не используйте down -v, если базу и вложения нужно сохранить.**

Для согласованной резервной копии в Debian:

```bash
backup_dir="backups/docker-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$backup_dir"
dc stop calendar
container_id=$(dc ps -a -q calendar)
sudo docker cp "$container_id:/data/." "$backup_dir"
dc start calendar
```

Перед запуском убедитесь, что копирование завершилось без ошибки. Отдельно сохраняйте .env и сертификаты. Текущая база, вложения, настройки, ключи, логи и образы не входят в Git-репозиторий. Установка на Windows без Docker описана в [DEPLOYMENT.md](../DEPLOYMENT.md).
