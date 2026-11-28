# OSPulse · 0.1.0

Система централизованного мониторинга Linux-серверов. Экспериментальный прототип, не production-ready.

## Установка сервера
```bash
curl -fsSL https://raw.githubusercontent.com/ogsvnv/ospulse/main/install-server.sh | bash
```
Требуются Git, Docker Compose, OpenSSL. Установщик спрашивает домен, создаёт секреты и запускает контейнеры. Настройте внешний HTTPS reverse proxy на 127.0.0.1:18080 (перезаписывайте X-Forwarded-Proto на https) и создайте администратора:
```bash
cd ~/ospulse
docker compose exec backend python manage.py createsuperuser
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

## Обновление
Добавьте -s -- --update после bash (или sudo bash). Перед обновлением сделайте резервную копию БД.

## Реализовано
Django REST API, PostgreSQL, SvelteKit SPA, плитки, страница узла, история последних 120 измерений, опрос каждые 5 секунд, CPU/RAM/swap/корневой диск/трафик/uptime/load, токены узлов, доступ к UI для staff.

## Ограничения
Пока нет TimescaleDB, Redis, Celery, WebSocket, автоматического удаления старых метрик, одноразовой регистрации, локального буфера агента, графического установщика, Docker/systemd/SMART/SSH мониторинга или удалённого управления. Вкладка инструментов — информационная заглушка. Не публикуйте без HTTPS и дополнительной проверки безопасности. Ссылки на установщики предназначены для текущей ветки main; перед запуском проверяйте содержимое скриптов.
