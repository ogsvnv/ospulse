# OSPulse · 0.1.0

Система централизованного мониторинга Linux-серверов. Экспериментальный прототип, не production-ready.

## Установка сервера
```bash
curl -fsSL https://raw.githubusercontent.com/ogsvnv/ospulse/main/install-server.sh | bash
```
Требуются Git, Docker Compose, OpenSSL. Установщик спрашивает домен, создаёт секреты и скачивает готовые Docker-образы из GHCR, без локальной сборки. После запуска установщик предлагает создать администратора, если активного суперпользователя ещё нет: логин, email (необязательно), пароль и его подтверждение. Пароль не сохраняется в .env. При обновлении существующая учётная запись сохраняется. Настройте внешний HTTPS reverse proxy на 127.0.0.1:18080 (перезаписывайте X-Forwarded-Proto на https) и зарегистрируйте первый узел:
```bash
cd ~/ospulse
docker compose exec backend python manage.py add_host park
```
Последняя команда выводит уникальный постоянный токен узла. Храните его в секрете. Вход: /admin/login/?next=/.

Порт можно изменить в `.env` (`OSPULSE_PORT=18080`) и применить через `docker compose up -d`. Для существующих установок порт сохраняется при обновлении.

## Установка агента (Ubuntu/Debian)
```bash
curl -fsSL https://raw.githubusercontent.com/ogsvnv/ospulse/main/install-agent.sh | sudo bash
```
Введите HTTPS-адрес и токен. Агент работает под отдельным пользователем ospulse как systemd service.
```bash
systemctl status ospulse-agent
journalctl -u ospulse-agent -f
```

## Docker-образы

GitHub Actions после успешных тестов и сборки frontend публикует:
- `ghcr.io/ogsvnv/ospulse-backend:latest`
- `ghcr.io/ogsvnv/ospulse-frontend:latest`

Поддерживаются linux/amd64 и linux/arm64. Оба образа также получают тег `sha-<полный SHA коммита>`. Для установки согласованной пары можно задать `OSPULSE_IMAGE_TAG=sha-...` в .env. Тег latest меняется после публикации обоих образов (обновление тегов не атомарно).

Для публичной установки оба пакета GHCR должны иметь видимость Public; если GitHub вернул denied, проверьте настройки Packages или авторизуйтесь в GHCR с разрешением read:packages.

PostgreSQL скачивается отдельно. Для новой базы можно выбрать уже имеющийся образ, например `OSPULSE_POSTGRES_IMAGE=postgres:16-alpine` в .env. Не меняйте основную версию PostgreSQL для существующего тома без миграции.

Локальная разработка: `docker compose -f compose.yaml -f compose.dev.yaml up -d --build`.

## Обновление
Добавьте -s -- --update после bash (или sudo bash). Перед обновлением сделайте резервную копию БД.

## Реализовано
Django REST API, PostgreSQL, SvelteKit SPA, плитки, страница узла, история последних 120 измерений, опрос каждые 5 секунд, CPU/RAM/swap/корневой диск/трафик/uptime/load, токены узлов, доступ к UI для staff.

## Ограничения
Пока нет TimescaleDB, Redis, Celery, WebSocket, автоматического удаления старых метрик, одноразовой регистрации, локального буфера агента, графического установщика, Docker/systemd/SMART/SSH мониторинга или удалённого управления. Вкладка инструментов — информационная заглушка. Не публикуйте без HTTPS и дополнительной проверки безопасности. Ссылки на установщики предназначены для текущей ветки main; перед запуском проверяйте содержимое скриптов.

## Локальная параллельная сборка и развёртывание

На рабочем компьютере (Lenovo), из чистой актуальной ветки main:

```bash
./deploy.sh --build-only   # только сборка и проверки
./deploy.sh                # сборка, проверки, передача образов по SSH на park
./deploy.sh --host park
```

Backend и frontend собираются одновременно из одного Git-коммита. Backend
проходит Django-тесты, frontend — production build. Образы передаются напрямую
по SSH (docker save/load), с отдельными локальными тегами local-sha-*; GHCR и
GitHub Actions не затрагиваются. Требуются Docker, Git, SSH и одинаковая
архитектура Docker-хоста и целевого сервера. На сервере должна существовать
установка ~/ospulse с .env и compose.yaml. Скрипт сохраняет текущий образ
PostgreSQL, порт, имя Compose-проекта и тома. Перед обновлением сделайте
резервную копию БД. Автоматического отката нет.

После локального развёртывания управляйте контейнерами на сервере через
`docker compose -f compose.local-release.yaml ps` (или logs, restart).
Исходные .env и compose.yaml не переписываются. Для возврата к образам GHCR
используйте обычный compose.yaml после синхронизации с GitHub и проверки
совместимости PostgreSQL; затем удалите локальный compose-файл вручную.
