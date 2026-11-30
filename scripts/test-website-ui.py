"""Exercise the built app on desktop and mobile against an isolated Django database."""

import os, sys, threading, mimetypes
from pathlib import Path
from wsgiref.simple_server import make_server, WSGIRequestHandler
import shutil
import tempfile

root = Path(__file__).resolve().parents[1]
scratch = tempfile.TemporaryDirectory()
sys.path.insert(0, str(root / "backend"))
os.environ.update(
    DJANGO_SECRET_KEY="browser-local", SECURE_COOKIES="0", DJANGO_SETTINGS_MODULE="config.settings"
)
os.chdir(scratch.name)
import django

django.setup()
from django.core.management import call_command
from django.contrib.auth import get_user_model
from django.core.wsgi import get_wsgi_application
from django.test import Client
from playwright.sync_api import sync_playwright

call_command("migrate", verbosity=0)
user, _ = get_user_model().objects.get_or_create(
    username="demo", defaults={"is_staff": True, "is_superuser": True}
)
client = Client()
client.force_login(user)
app = get_wsgi_application()
build = root / "frontend/build"


def route(env, start):
    url = env["PATH_INFO"]
    if url.startswith("/api/"):
        return app(env, start)
    p = build / url.lstrip("/")
    if not p.resolve().is_relative_to(build) or not p.is_file():
        p = build / "index.html"
    start("200 OK", [("Content-Type", mimetypes.guess_type(p)[0] or "application/octet-stream")])
    return [p.read_bytes()]


class Quiet(WSGIRequestHandler):
    def log_message(self, *a):
        pass


server = make_server("127.0.0.1", 45433, route, handler_class=Quiet)
threading.Thread(target=server.serve_forever, daemon=True).start()
with sync_playwright() as pw:
    browser = pw.chromium.launch(
        executable_path=os.getenv("CHROME_BIN")
        or shutil.which("google-chrome")
        or shutil.which("chromium"),
        args=["--no-sandbox", "--disable-dev-shm-usage"],
    )
    for width in (1280, 390):
        page = browser.new_page(viewport={"width": width, "height": 845})
        page.set_default_timeout(4500)
        page.context.add_cookies(
            [
                dict(
                    name="sessionid",
                    value=client.cookies["sessionid"].value,
                    url="http://127.0.0.1:45433",
                )
            ]
        )
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto("http://127.0.0.1:45433/sites/")
        page.get_by_role("button", name="Все сайты", exact=True).click()
        page.get_by_role("button", name="+ Добавить сайт", exact=True).click()
        name = "Browser " + str(width)
        page.get_by_label("Название", exact=True).fill(name)
        page.get_by_label("URL", exact=True).fill("https://example.com/hidden")
        page.get_by_role("button", name="Сохранить", exact=True).click()
        page.get_by_role("button", name=name, exact=True).first.click()
        page.get_by_text("История доступности", exact=True).wait_for()
        page.get_by_role("button", name="Редактировать", exact=True).click()
        name += " edited"
        page.get_by_label("Название", exact=True).fill(name)
        page.get_by_role("button", name="Сохранить", exact=True).click()
        page.get_by_role("heading", name=name + " · Ожидание").wait_for()
        page.get_by_text("Зависимости инфраструктуры", exact=True).click()
        page.get_by_role("button", name="Проверить все точки", exact=True).click()
        page.get_by_text("Скачать CSV", exact=True).wait_for()
        for tab in (
            "Матрица доступности",
            "Точки проверки",
            "Инциденты",
            "SSL-сертификаты",
            "Домены",
            "SLA",
            "Инструменты",
            "Периоды обслуживания",
            "Status Page",
            "Настройки",
        ):
            page.get_by_role("button", name=tab, exact=True).click()
        page.get_by_label("Хранение журнала, суток").wait_for()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), width
        assert not errors, errors
        print("browser flow OK", width, flush=True)
        page.close()
    public = browser.new_page()
    public.goto("http://127.0.0.1:45433/status/")
    public.get_by_text("Страница не опубликована.").wait_for()
    print("anonymous status route OK")
    browser.close()
server.shutdown()
