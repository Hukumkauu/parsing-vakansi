"""«Работа России»: полная выгрузка всех вакансий страны из открытых данных.

Набор данных «Вакансии всех регионов России из ЕЦП «Работа в России»»:
https://opendata.trudvsem.ru/7710538364-vacancy (около 1,8 ГБ, обновляется ежедневно).

В отличие от поиска (не больше нескольких сотен вакансий на запрос) выгрузка
содержит все опубликованные вакансии. Файл читается потоком и на диск не
сохраняется: из него берутся только вакансии отслеживаемых должностей
в отслеживаемых городах.
"""
import csv
import io
import logging
import re

import requests

from ..models import Vacancy, experience_from_years
from ..normalize import clean
from ..skills import clean_html
from .base import BaseSource

log = logging.getLogger(__name__)

DATA_URL = "https://opendata.trudvsem.ru/csv/vacancy.csv"
csv.field_size_limit(100_000_000)  # в описаниях вакансий бывают очень длинные тексты

# Города федерального значения: вся область = город
FEDERAL_CITIES = {"москва": "7700000000000", "санкт-петербург": "7800000000000", "севастополь": "9200000000000"}
ALL_RUSSIA = {"", "россия", "вся россия", "рф"}


def _num(value):
    try:
        value = float(str(value).replace(" ", "").replace(",", "."))
    except ValueError:
        return None
    return value if value > 0 else None


def location_key(location):
    """Как найти город в адресе вакансии: (код региона или None, шаблон «Город ...» или None)."""
    loc = clean(location)
    if loc in ALL_RUSSIA:
        return None, None
    if loc in FEDERAL_CITIES:
        return FEDERAL_CITIES[loc], None
    # В адресах «Работы России» город записан как «Город Воронеж»: так не путаются
    # Красноярск и Краснодар, а город не смешивается со своей областью
    return None, re.compile(r"\b(?:город|г)\s+" + re.escape(loc) + r"\b")


def in_location(key, region_code, address):
    code, pattern = key
    if code is None and pattern is None:
        return True
    if code:
        return region_code == code
    return bool(pattern.search(clean(address)))


class TrudvsemFullSource(BaseSource):
    name = "trudvsem_full"
    title = "Работа России (полная выгрузка)"
    bulk = True  # не ищет по запросам, а читает всю выгрузку сразу

    def fetch_all(self, locations, match):
        """Читает выгрузку. locations - отслеживаемые города, match(название, требования) ->
        (список должностей, пометка). Возвращает список (Vacancy, город)."""
        keys = {loc: location_key(loc) for loc in locations}
        result, total = [], 0
        log.info("Работа России: скачиваю полную выгрузку вакансий (около 1,8 ГБ, читается потоком)...")
        with requests.get(DATA_URL, stream=True, timeout=120,
                          headers={"User-Agent": self.session.headers["User-Agent"]}) as resp:
            resp.raise_for_status()
            resp.raw.decode_content = True
            text = io.TextIOWrapper(resp.raw, encoding="utf-8", errors="replace", newline="")
            reader = csv.reader(text, delimiter="|", quoting=csv.QUOTE_NONE)
            header = next(reader)
            col = {name: i for i, name in enumerate(header)}
            need = ("id", "stateRegionCode", "vacancyName", "salaryMin", "salaryMax", "vacancyAddress",
                    "regionName", "fullCompanyName", "experienceRequirements", "scheduleType", "busyType",
                    "vacancyUrl", "deleted", "responsibilities", "positionRequirements", "hardSkills", "skills",
                    "qualifications")
            missing = [n for n in need if n not in col]
            if missing:
                raise RuntimeError(f"в выгрузке нет столбцов: {', '.join(missing)}")
            for row in reader:
                total += 1
                if total % 100_000 == 0:
                    log.info("Работа России: прочитано %d вакансий, подходящих %d", total, len(result))
                if len(row) != len(header) or row[col["deleted"]] == "True":
                    continue
                title = row[col["vacancyName"]]
                text_desc = clean_html(" ".join(row[col[k]] for k in (
                    "positionRequirements", "responsibilities", "hardSkills", "skills", "qualifications")))
                positions, note = match(title, text_desc)
                if not positions:
                    continue
                address = row[col["vacancyAddress"]] or row[col["regionName"]]
                cities = [loc for loc, key in keys.items()
                          if in_location(key, row[col["stateRegionCode"]], address)]
                if not cities:
                    continue
                schedule = row[col["scheduleType"]]
                vac = Vacancy(
                    source="trudvsem",
                    external_id=row[col["id"]],
                    title=title,
                    url=row[col["vacancyUrl"]],
                    employer=row[col["fullCompanyName"]],
                    region=row[col["regionName"]],
                    salary_from=_num(row[col["salaryMin"]]),
                    salary_to=_num(row[col["salaryMax"]]),
                    currency="RUR",
                    experience=experience_from_years(row[col["experienceRequirements"]]),
                    employment=row[col["busyType"]],
                    schedule=schedule,
                    remote="удал" in schedule.lower(),
                    description=text_desc[:2000],
                )
                for position in positions:
                    copy = Vacancy(**{**vac.__dict__, "profession": position, "note": note})
                    for city in cities:
                        result.append((copy, city))
        log.info("Работа России: всего в выгрузке %d вакансий, по нашим должностям и городам %d",
                 total, len(result))
        self.last_total = total
        return result

    def search(self, query, limit, region=None):
        return []  # поиск по запросам делает обычный источник «trudvsem»
