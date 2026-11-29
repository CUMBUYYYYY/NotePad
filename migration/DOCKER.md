# Notepad в Docker

Сборка запускает календарь и его Telegram-планировщик в одном Linux-контейнере, с HTTPS на порту 8443. SQLite и загруженные файлы сохраняются в именованном томе `notepad_calendar_data`. Текущая база с Windows автоматически не переносится: при первом запуске том пустой. Если том с таким именем уже существует, используются его данные — перемещение папки или повторный запуск не очищает базу.

Все команды ниже выполняются из папки migration. В ней собраны Compose, образ, файлы сборки и инструкция. Исходники для пересборки остаются в соседней папке `../fastapi_project`; секреты и сертификаты внутри migration используются текущим контейнером.

## 1. Установите Docker

На Windows установите [Docker Desktop](https://docs.docker.com/desktop/setup/install/windows-install/) с WSL 2 и Linux containers. Запустите Docker Desktop, дождитесь готовности движка и откройте новое окно PowerShell:

```powershell
docker --version
docker compose version
docker info
```

Если команда не найдена, проверьте установку и откройте новый терминал. Python на хосте для работы контейнера не требуется. Для Linux-сервера нужны Docker Engine и Compose plugin.

## 2. Подготовьте настройки и сертификат

Команды ниже выполняются из папки migration, рядом с [compose.yaml](./compose.yaml):

```powershell
cd C:\Users\denis\OneDrive\Desktop\Notepad\migration
# Не загружать .env в интерполятор Compose: приложение читает его само.
$env:COMPOSE_DISABLE_ENV_FILE = '1'
docker load -i .\images.tar
```

Используются существующие файлы:

- `.env` в папке migration: `APP_SECRET_KEY`, `APP_PASSWORD_HASH`, необязательные `TELEGRAM_BOT_TOKEN` и `TELEGRAM_BOT_USERNAME`.
- `fastapi_project/certs/notepad-cert.pem` и `notepad-key.pem`.

Они подключаются только при запуске, в режиме чтения, и не включаются в образ. Приложение само читает смонтированный `.env`: хеш с символами `$` не передаётся через интерполяцию Compose. Путь базы и загрузок, production и защищённые cookies заданы в Compose, поэтому старые Windows-пути из `.env` внутри контейнера не используются.

Случайный секрет должен содержать не менее 32 символов. Для новой установки сначала подготовьте `.env` с хешем выбранного пароля согласно [DEPLOYMENT.md](../DEPLOYMENT.md). Не оставляйте значения-заглушки из примера. Пароль входа для новой базы — тот, из которого сделан `APP_PASSWORD_HASH`; если позднее вы меняли пароль через профиль, он может отличаться.

Если пересобираете образ из исходников вместо загрузки архива, выполните `docker compose build`. Для этого рядом с migration нужна исходная папка `../fastapi_project`. Dockerfile и его файл исключений находятся здесь, в migration; секреты, сертификаты, архивы и базы в сборку не попадают.

Если сертификата ещё нет, создайте его после сборки образа. Подставьте IP компьютера, по которому пользователи будут открывать календарь:

```powershell
New-Item -ItemType Directory -Force .\fastapi_project\certs | Out-Null
$notepadCertDir = (Resolve-Path .\fastapi_project\certs).Path
docker run --rm --user 0 --mount "type=bind,source=$notepadCertDir,target=/app/fastapi_project/certs" notepad-calendar:local python generate_local_cert.py 192.168.31.244
```

Эта команда записывает оба файла сертификата и перезапишет их, если они существуют. Для текущей установки с готовым сертификатом её пропустите. Сертификат должен включать используемый IP или имя сервера; самоподписанный сертификат вызывает предупреждение браузера до настройки доверия.

На Linux UID 10001 контейнера должен иметь право чтения `.env`, ключа и сертификата и прохода через их каталоги. Не делайте ключ общедоступным: выдайте чтение UID/GID контейнера средствами файловой системы.

## 3. Создайте администратора в новой базе

```powershell
docker compose run --rm --no-deps calendar python /app/docker/bootstrap_admin.py
```

Команда создаёт таблицы и пользователя `admin` из хеша в `.env`. Старые события, группы и пользователи не импортируются. Повторный запуск при наличии пользователей ничего не изменяет и не сбрасывает пароли. Инициализация запускает только работу с базой, без Telegram-планировщика.

## 4. Переключите сервер и запустите контейнер

Перед запуском остановите прежний календарь, запущенный через `run_https.ps1` (Ctrl+C в его терминале). Это освобождает 8443 и прекращает опрос того же Telegram-бота. Два сервера с одним токеном одновременно запускать не нужно; один контейнер использует один worker.

```powershell
docker compose up -d --no-build
docker compose ps
docker compose logs --tail=50 calendar
curl.exe -k https://localhost:8443/health
```

Ожидаемый ответ: `{"status":"healthy"}`. Откройте `https://localhost:8443` на сервере или `https://192.168.31.244:8443` с другого компьютера локальной сети. Войдите как `admin` с паролем, соответствующим хешу из `.env`.

Порт 8443 публикуется на сетевых интерфейсах компьютера; доступ из локальной сети зависит также от Firewall. Правило для Windows приведено в [DEPLOYMENT.md](../DEPLOYMENT.md). Docker не выполняет настройку проброса порта на маршрутизаторе. Telegram использует исходящие соединения — отдельный входящий порт для него не требуется.

## Управление

```powershell
# Смотреть журнал; Ctrl+C прекращает просмотр, контейнер продолжает работать.
docker compose logs -f --tail=100 calendar

# Перезапуск после изменения содержимого .env или сертификатов.
docker compose restart calendar

# Обновить код и образ.
docker compose up -d --build

# Остановить и удалить контейнер, сохранив том с данными.
docker compose down

# Снова запустить.
docker compose up -d
```

Не добавляйте `-v` к `down`, если данные нужно сохранить: этот флаг удаляет именованный том с базой и вложениями. Не удаляйте том через Docker Desktop. Том сохраняется между пересборками и перезапусками. Автозапуск контейнера требует работающего Docker Engine; на Windows включите запуск Docker Desktop при входе, если он нужен.

## Резервное копирование

Для согласованной копии базы и вложений остановите контейнер, скопируйте весь каталог данных и включите его снова:

```powershell
$notepadBackup = Join-Path $PWD ('backups\docker-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
New-Item -ItemType Directory -Path $notepadBackup | Out-Null
docker compose stop calendar
$notepadContainer = docker compose ps -a -q calendar
if (-not $notepadContainer) { throw 'Container not found; check docker compose ps -a.' }
docker cp "${notepadContainer}:/data/." $notepadBackup
if ($LASTEXITCODE -ne 0) { throw 'Backup failed; inspect the error before continuing.' }
docker compose start calendar
```

Храните также отдельные защищённые копии `.env` и сертификатов. Не публикуйте их с исходниками. Том Docker не заменяет резервное копирование.

Если запуск не удался, смотрите `docker compose logs --tail=100 calendar`: типичные причины — отсутствующий или недоступный ключ, незаданный секрет, неправильный хеш или уже занятый порт.
