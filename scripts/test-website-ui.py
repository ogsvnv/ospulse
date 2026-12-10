"""Exercise the built app on desktop and mobile against an isolated Django database."""

import os, sys, threading, mimetypes, re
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
from django.utils import timezone
from monitor.models import Host, Sample
from playwright.sync_api import sync_playwright

call_command("migrate", verbosity=0)
user, _ = get_user_model().objects.get_or_create(
    username="demo", defaults={"is_staff": True, "is_superuser": True}
)
client = Client()
client.force_login(user)
staff_user, _ = get_user_model().objects.get_or_create(username="staff-settings", defaults={"is_staff":True})
staff_client = Client()
staff_client.force_login(staff_user)
fixture = Host.objects.create(name="Demo node", token_hash="a"*64, last_seen=timezone.now(), agent_version="26.12.11.2", latest={"cpu":27,"ram":42,"swap":3,"disk":56,"rx":1024,"tx":2048,"uptime":86400,"load":0.5,"os":"Demo Linux"})
Sample.objects.create(host=fixture,metrics=fixture.latest)
assert client.get("/admin/", HTTP_HOST="127.0.0.1").status_code == 200
assert b"OSPulse" in client.get("/admin/", HTTP_HOST="127.0.0.1").content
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
    for width in (320, 390, 768, 1024, 1280, 1440, 1920):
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
        def navigate(label):
            if width <= 800:
                page.get_by_role("button", name="☰ Меню").click()
            page.get_by_role("navigation",name="Главное меню").get_by_role("link", name=label, exact=True).click()

        page.locator("[data-overview-mode]").wait_for()
        navigate("Настройки")
        for theme in ("light","system","dark"):
            page.get_by_label("Тема оформления").select_option(theme)
            page.wait_for_function("(theme) => document.documentElement.dataset.theme === theme && !document.querySelector('#appearance select').disabled",arg=theme)
            page.reload()
            page.wait_for_function("(theme) => document.documentElement.dataset.theme === theme && document.querySelector('#appearance select')?.value === theme",arg=theme)
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (theme,width)
        navigate("Серверы")
        page.get_by_role("link",name=re.compile("Demo node")).wait_for()
        card = page.locator("[data-server-card]")
        assert card.count() == 1
        for metric in ("CPU", "RAM", "Диск /", "Load Average"):
            card.get_by_text(metric, exact=True).wait_for()
        card.get_by_text("IP не определён", exact=True).wait_for()
        page.get_by_label("Поиск серверов").fill("missing-node")
        page.get_by_text("Нет серверов по выбранным фильтрам.").wait_for()
        page.get_by_label("Поиск серверов").fill("")
        page.get_by_role("link",name=re.compile("Demo node")).click()
        page.get_by_role("heading",name="Demo node",exact=True).wait_for()
        for tab in ("Ресурсы","Сеть","Диски","Модули","Доступность","Сайты","Инструменты","Обзор"):
            page.get_by_role("navigation",name="Разделы сервера").get_by_role("button",name=tab,exact=True).click()
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (tab,width)
        navigate("Сайты")
        page.locator("[data-overview-mode]").wait_for()
        assert page.get_by_label("Вариант отображения информации").count() == 0
        assert page.get_by_label("Компактный режим").count() == 0
        assert page.get_by_label("Проблемные сайты сверху").count() == 0
        assert page.get_by_role("button", name="Полный экран", exact=True).count() == 0
        for mode in ("list", "hosts", "noc", "cards"):
            navigate("Настройки")
            control = page.get_by_label("Вариант отображения информации")
            control.select_option(mode)
            page.wait_for_function("(mode) => {const e=document.querySelector('#site-interface select'); return e?.value===mode && !e.closest('fieldset').disabled}", arg=mode)
            page.reload()
            page.wait_for_function("(mode) => document.querySelector('#site-interface select')?.value === mode", arg=mode)
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (mode,width)
            navigate("Сайты")
            page.locator('[data-overview-mode="'+mode+'"]').wait_for()
        navigate("Настройки")
        page.get_by_label("Компактный режим").check()
        page.wait_for_function("!document.querySelector('#site-interface fieldset')?.disabled")
        # A browser without Fullscreen API must still get the CSS presentation.
        if width == 320:
            page.evaluate("document.documentElement.requestFullscreen = undefined")
        page.get_by_role("button", name="Полный экран", exact=True).click()
        page.get_by_role("button", name="Выйти из полного экрана").wait_for()
        page.locator(".overview-frame.wide").wait_for()
        page.get_by_role("button", name="Выйти из полного экрана").click()
        page.locator(".overview-frame.wide").wait_for(state="detached")
        if width <= 800:
            toggle = page.get_by_role("button", name="☰ Меню")
            toggle.click()
            page.keyboard.press("Escape")
            assert toggle.evaluate("el => el === document.activeElement")
        navigate("Все сайты")
        page.go_back()
        page.locator("[data-overview-mode]").wait_for()
        page.go_forward()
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
            navigate(tab)
        page.get_by_role("heading",name="Настройки",exact=True).wait_for()
        assert page.get_by_role("combobox", name="Раздел", exact=True).count() == 0
        for heading in ("Общие настройки", "Интерфейс обзора сайтов", "Мониторинг сайтов", "Status Page", "Триггеры и пороги", "Telegram и получатели"):
            page.get_by_role("heading", name=heading, exact=True).wait_for()
        page.get_by_label("Хранение журнала, суток").wait_for()
        page.locator("#alert-rules summary").click()
        page.get_by_role("button",name="Сохранить правила",exact=True).wait_for()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), ("rules",width)
        page.locator("#alert-rules summary").click()
        page.locator("#telegram summary").click()
        page.get_by_role("button",name="Сохранить Telegram",exact=True).wait_for()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), ("telegram",width)
        page.locator("#telegram summary").click()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), width
        page.set_viewport_size({"width":390 if width > 800 else 1280,"height":700})
        assert page.get_by_label("Компактный режим").is_checked()
        if width in (390,1440):
            screenshots = root / "artifacts" / "redesign"
            screenshots.mkdir(parents=True,exist_ok=True)
            page.screenshot(path=str(screenshots / f"settings-{width}.png"),full_page=True)
            page.goto("http://127.0.0.1:45433/")
            page.get_by_role("link",name=re.compile("Demo node")).wait_for()
            page.screenshot(path=str(screenshots / f"servers-{width}.png"),full_page=True)
            page.goto("http://127.0.0.1:45433/sites/")
            page.locator("[data-overview-mode]").wait_for()
            page.get_by_text("Точки проверки",exact=True).last.wait_for()
            page.screenshot(path=str(screenshots / f"sites-{width}.png"),full_page=True)
        page.goto("http://127.0.0.1:45433/about/")
        page.get_by_role("heading", name="О проекте", exact=True).wait_for()
        for release in re.findall(r"^## (\d+\.\d+\.\d+)(?:[ \t]+[^\n]*)?$", (root / "CHANGELOG.md").read_text(), re.M):
            page.locator("summary").filter(has_text=release).wait_for()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), width
        assert not errors, errors
        print("browser flow OK", width, flush=True)
        page.close()
    staff = browser.new_page(viewport={"width":390,"height":845})
    staff.context.add_cookies([dict(name="sessionid",value=staff_client.cookies["sessionid"].value,url="http://127.0.0.1:45433")])
    staff.goto("http://127.0.0.1:45433/settings/")
    staff.get_by_label("Вариант отображения информации").wait_for()
    assert staff.get_by_label("Вариант отображения информации").input_value() == "cards"
    assert not staff.get_by_label("Компактный режим").is_checked()
    assert staff.get_by_label("Тема оформления").input_value() == "dark"
    assert staff.locator("#alert-rules,#telegram,#site-monitoring,#publication").count() == 0
    staff.close()
    legacy = browser.new_page()
    legacy.context.add_cookies([dict(name="sessionid",value=client.cookies["sessionid"].value,url="http://127.0.0.1:45433")])
    legacy.goto("http://127.0.0.1:45433/alerts/?tab=rules")
    legacy.wait_for_url("**/settings/#alert-rules")
    legacy.get_by_role("button",name="Сохранить правила",exact=True).wait_for()
    legacy.goto("http://127.0.0.1:45433/alerts/?tab=telegram")
    legacy.wait_for_url("**/settings/#telegram")
    legacy.get_by_role("button",name="Сохранить Telegram",exact=True).wait_for()
    legacy.close()
    public = browser.new_page()
    public.goto("http://127.0.0.1:45433/status/")
    public.get_by_text("Страница не опубликована.").wait_for()
    print("anonymous status route OK")
    public.goto("http://127.0.0.1:45433/login/")
    public.get_by_role("button",name="Войти").wait_for()
    assert public.get_by_role("navigation").count() == 0
    browser.close()
server.shutdown()
