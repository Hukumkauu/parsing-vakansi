"""Мониторинг уровня заработных плат.

    python main.py init              создать Excel-файл с настройками
    python main.py run               собрать данные и обновить отчёт в Excel
    python main.py run --open        то же и открыть файл
    python main.py schedule          запускать мониторинг автоматически (Windows)
    python main.py unschedule        отключить автоматический запуск
    python main.py                   окно программы: выбор должностей и городов, запуск сбора
"""
import argparse
import contextlib
import datetime
import logging
import os
import subprocess
import sys

from vacancy_monitor import html_report, pipeline
from vacancy_monitor.sources import SOURCES, build_sources
from vacancy_monitor.storage import Storage
from vacancy_monitor.workbook import WorkbookLocked, create_template, read_config, write_report

DEFAULT_FILE = "Мониторинг зарплат.xlsx"
TASK_NAME = "Мониторинг зарплат"
FROZEN = getattr(sys, "frozen", False)  # запущено как .exe
APP_DIR = os.path.dirname(sys.executable if FROZEN else os.path.abspath(__file__))
USER_AGENT = os.environ.get("VACANCY_USER_AGENT", "SalaryMonitor/1.0")


def cmd_init(args):
    if os.path.exists(args.file) and not args.force:
        print(f"Файл уже есть: {os.path.abspath(args.file)}")
        print("Чтобы создать заново (настройки будут потеряны), добавьте --force")
        return 1
    create_template(args.file)
    print(f"Создан файл: {os.path.abspath(args.file)}")
    again = "запустите программу снова" if FROZEN else "выполните: python main.py run"
    print(f"Должности, локации и вилки банка можно поменять во вкладках «Настройки мониторинга» и «Наша зп», затем {again}")
    return 0


def cmd_run(args):
    if not os.path.exists(args.file):
        print(f"Нет файла {args.file}. Сначала выполните: python main.py init")
        return 1
    config = read_config(args.file)
    targets, params = config["targets"], config["params"]
    only = getattr(args, "only", None)  # выбор должностей и городов в окне программы
    if only:
        targets = [t for t in config["all_targets"] if t["position"] in only[0] and t["location"] in only[1]]
    if not targets:
        print("В «Настройках мониторинга» нет ни одной включённой должности")
        return 1
    unknown = [s for s in params["sources"] if s not in SOURCES]
    if unknown:
        print(f"Неизвестные источники: {', '.join(unknown)}. Доступны: {', '.join(SOURCES)}")
        return 1
    sources = [s for s in build_sources(params["sources"], USER_AGENT) if s.is_available()]
    skipped = set(params["sources"]) - {s.name for s in sources}
    if skipped:
        print(f"Пропущены (нет ключа API): {', '.join(sorted(skipped))}")
    if not sources:
        print("Нет доступных источников")
        return 1

    print(f"Должностей и локаций: {len(targets)}, источники: {', '.join(s.title for s in sources)}")
    raw, worked = pipeline.collect(targets, sources, params["limit"], config["dictionary"])
    result = pipeline.process(raw, targets, config["dictionary"], config["our_pay"], params["min_sample"])
    result["sources"] = [pipeline.SOURCE_TITLES.get(s, s) for s in worked]
    result["raw"] = raw  # для вкладки «Сводка»: сколько собрано с каждого сайта

    storage = Storage(args.db)
    storage.save_run(result["date"], worked, result["stats"])
    history = storage.history()
    for h in history:
        h["date"] = datetime.date.fromisoformat(h["date"])

    try:
        write_report(args.file, result, history, result["new_synonyms"], enabled=only)
    except WorkbookLocked as exc:
        print(exc)
        return 1

    d = result["dropped_detail"]
    print(f"\nСобрано вакансий: {len(raw)}")
    unique_used = len({(v["source"], v["external_id"]) for v in result["used"]})
    print(f"В расчёте: {unique_used} уникальных вакансий (с учётом строк по городам и «Россия»: "
          f"{len(result['used'])}), в «Прочее»: {len(result['other'])}")
    print(f"Отсеяно: повторы {d['повтор']}, массовые объявления {d['массовые объявления']}, "
          f"военная служба {d['военная служба']}, "
          f"ошибки в зарплате {d['ошибка в зарплате']}, выбросы {d['выброс']}, без зарплаты {d['без зарплаты']}")
    if result["new_synonyms"]:
        print(f"В словарь добавлено новых названий для проверки: {len(result['new_synonyms'])}")
    page = html_report.build(result, os.path.splitext(args.file)[0] + ".html", params["min_sample"])
    if getattr(args, "site", None):  # версия для открытого сайта, без вилок банка
        site = html_report.build(result, os.path.join(args.site, "index.html"), params["min_sample"], public=True)
        print(f"Страница для сайта (без вилок банка): {os.path.abspath(site)}")
    print(f"\nОтчёт обновлён: {os.path.abspath(args.file)}")
    print(f"Страница с подбором по профессии: {os.path.abspath(page)}")
    if args.open and sys.platform == "win32":
        os.startfile(os.path.abspath(args.file))
        os.startfile(os.path.abspath(page))
    return 0


def cmd_schedule(args):
    if sys.platform != "win32":
        print("Автоматический запуск настраивается только в Windows")
        return 1
    period = str(read_config(args.file)["params"]["period"]).lower() if os.path.exists(args.file) else ""
    target = f'"{sys.executable}"' if FROZEN else f'"{sys.executable}" main.py'
    command = f'cmd /c cd /d "{APP_DIR}" && {target} run --file "{os.path.abspath(args.file)}"'
    if period.startswith("ежемес"):
        when = ["/SC", "MONTHLY", "/D", "1"]
        text = "каждое 1-е число месяца"
    else:
        when = ["/SC", "WEEKLY", "/D", "MON"]
        text = "каждый понедельник"
    cmd = ["schtasks", "/Create", "/F", "/TN", TASK_NAME, "/TR", command, *when, "/ST", args.time]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        print(res.stdout or res.stderr)
        return 1
    print(f"Готово: мониторинг будет запускаться {text} в {args.time} (компьютер должен быть включён)")
    print("Изменить периодичность: поле «Периодичность» в настройках, затем снова python main.py schedule")
    return 0


def cmd_unschedule(args):
    res = subprocess.run(["schtasks", "/Delete", "/F", "/TN", TASK_NAME], capture_output=True, text=True)
    print("Автоматический запуск отключён" if res.returncode == 0 else (res.stdout or res.stderr))
    return res.returncode


class _LineWriter:
    """Передаёт строки, которые печатает программа, в окно."""

    def __init__(self, emit):
        self.emit, self.buf = emit, ""

    def write(self, text):
        self.buf += text
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            if line.strip():
                self.emit(line)

    def flush(self):
        pass


def run_for_gui(file, emit, enabled=None):
    """Запуск сбора из окна: всё, что печатается, уходит в журнал окна.
    enabled - (должности, города), отмеченные галочками."""
    args = argparse.Namespace(file=file, db="data/history.db", force=False, open=False, only=enabled)
    with contextlib.redirect_stdout(_LineWriter(emit)):
        return cmd_run(args)


def ask_superjob_key():
    print("Ключ SuperJob не найден. Без него вакансии берутся только с «Работы России».")
    print("Бесплатный ключ: https://api.superjob.ru/register (поле Secret key)")
    key = input("Вставьте ключ правой кнопкой мыши и нажмите Enter (или просто Enter, чтобы пропустить): ").strip()
    if key:
        os.environ["SUPERJOB_KEY"] = key
        if sys.platform == "win32":
            subprocess.run(["setx", "SUPERJOB_KEY", key], capture_output=True)
        print("Ключ сохранён.")
    print()


def interactive():
    """Запуск двойным щелчком: всё делается само, в конце открывается отчёт."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    print("=" * 44)
    print("  Мониторинг уровня заработных плат")
    print("=" * 44, "\n")
    if not os.environ.get("SUPERJOB_KEY"):
        ask_superjob_key()
    args = argparse.Namespace(file=DEFAULT_FILE, db="data/history.db", force=False, open=True)
    if not os.path.exists(args.file):
        cmd_init(args)
        print()
    print("Сбор данных и расчёт, это займёт несколько минут.")
    print(f"Если файл «{DEFAULT_FILE}» открыт в Excel - закройте его.\n")
    try:
        code = cmd_run(args)
    except Exception as exc:  # чтобы окно не закрылось без объяснения
        print(f"\nОшибка: {exc}")
        code = 1
    print("\nГотово, отчёт открыт в Excel." if code == 0 else "\nОтчёт не обновлён, причина написана выше.")
    input("Нажмите Enter, чтобы закрыть окно...")
    return code


def main():
    # Программа с окном (без консоли): вывод пишется в журнал рядом с программой
    if sys.stdout is None or sys.stderr is None:
        os.makedirs(os.path.join(APP_DIR, "data"), exist_ok=True)
        log_file = open(os.path.join(APP_DIR, "data", "monitoring.log"), "a", encoding="utf-8")  # noqa: SIM115
        sys.stdout = sys.stdout or log_file
        sys.stderr = sys.stderr or log_file
    # Русские буквы не должны ломать вывод в файл или в Планировщике Windows
    for stream in (sys.stdout, sys.stderr):
        if stream and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Мониторинг уровня заработных плат")
    parser.add_argument("--file", default=DEFAULT_FILE, help="Excel-файл мониторинга")
    parser.add_argument("--db", default="data/history.db", help="база истории замеров")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="создать Excel-файл с настройками")
    p.add_argument("--force", action="store_true", help="перезаписать существующий файл")
    p = sub.add_parser("run", help="собрать данные и обновить отчёт")
    p.add_argument("--open", action="store_true", help="открыть файл после обновления")
    p.add_argument("--site", help="папка для страницы открытого сайта (без вилок банка)")
    p = sub.add_parser("schedule", help="автоматический запуск по расписанию (Windows)")
    p.add_argument("--time", default="09:00", help="время запуска, по умолчанию 09:00")
    sub.add_parser("unschedule", help="отключить автоматический запуск")

    # --file и --db можно писать и после команды
    for action in list(parser._actions):
        if action.dest in ("file", "db"):
            for subparser in sub.choices.values():
                subparser.add_argument(f"--{action.dest}", default=argparse.SUPPRESS, help=action.help)

    if FROZEN:
        os.chdir(APP_DIR)  # файлы отчёта и истории лежат рядом с .exe
    if len(sys.argv) == 1:
        try:
            from vacancy_monitor.gui import run_gui
        except ImportError:  # нет поддержки окон - работаем в консоли
            return interactive()
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
        return run_gui(DEFAULT_FILE, run_for_gui)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    handlers = {"init": cmd_init, "run": cmd_run, "schedule": cmd_schedule, "unschedule": cmd_unschedule}
    return handlers[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
