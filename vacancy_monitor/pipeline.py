"""Цепочка мониторинга: собрать данные → убрать дубли и ошибки → привести
должности к единому виду → посчитать показатели → сравнить с вилками банка."""
import logging
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from dataclasses import asdict
from datetime import date
from statistics import median

from . import filters
from .models import EXPERIENCE_LEVELS
from .normalize import GENERIC_IT, LANGUAGES, Normalizer, clean
from .sources import HHSource
from .sources.trudvsem import CITY_TO_REGION
from .workbook import compare

log = logging.getLogger(__name__)

SOURCE_TITLES = {"hh": "HeadHunter", "trudvsem": "Работа России", "superjob": "SuperJob",
                 "trudvsem_full": "Работа России (полная выгрузка)"}

# Явные ошибки в зарплатах
SALARY_MIN, SALARY_MAX = 10_000, 2_000_000
# Запасные курсы (сколько единиц валюты за 1 рубль), если hh недоступен
FALLBACK_RATES = {"RUR": 1.0, "RUB": 1.0, "USD": 0.0125, "EUR": 0.0108, "KZT": 6.2}

AMBIGUOUS = "в требованиях несколько языков"
IN_CALC = "в расчёте"

# Массовые однотипные объявления: не меньше 20 штук, больше половины выборки,
# медиана отличается от остальных вакансий той же должности больше чем на 40%
MASS_MIN, MASS_SHARE, MASS_GAP = 20, 0.5, 0.4

ALL_RUSSIA = {"", "россия", "вся россия", "рф"}


def percentile(values, p):
    if not values:
        return None
    values = sorted(values)
    k = (len(values) - 1) * p
    low = int(k)
    high = min(low + 1, len(values) - 1)
    return values[low] + (values[high] - values[low]) * (k - low)


def location_matches(location, region):
    loc = clean(location)
    if loc in ALL_RUSSIA:
        return True
    reg = clean(region)
    keys = [w[:5] for w in loc.split() if len(w) >= 3]
    mapped = CITY_TO_REGION.get(loc)
    if mapped:
        keys.append(clean(mapped).split()[0][:6])
    return any(k in reg for k in keys)


def collect(targets, sources, limit, dictionary=()):
    """Шаг 1. Сбор вакансий по каждой должности и локации со всех сайтов."""
    rates = dict(FALLBACK_RATES)
    for src in sources:
        if isinstance(src, HHSource):
            rates.update(src.currency_rates())
    raw, worked = [], set()

    # Полные выгрузки (без поиска по запросам): берутся вакансии отслеживаемых должностей и городов
    tracked = {(t["position"], t["location"]) for t in targets}
    bulk = [src for src in sources if getattr(src, "bulk", False)]
    if bulk:
        normalizer = Normalizer([t["position"] for t in targets], dictionary)

        positions = {t["position"] for t in targets}

        def match(title, text=""):
            """Должности для вакансии и пометка. Общее название с несколькими языками
            в требованиях («Программист: Python, Java») не учитывается, но показывается в списке."""
            position = normalizer.normalize(title, text)[0]
            if position:
                return [position], ""
            if GENERIC_IT.search(clean(title)):
                langs = [p for p, rx in LANGUAGES if p in positions and rx.search(text)]
                if len(langs) > 1:
                    return langs, AMBIGUOUS
            return [], ""

        for src in bulk:
            try:
                found = src.fetch_all(sorted({t["location"] for t in targets}), match)
            except Exception as exc:  # выгрузка недоступна - продолжаем с остальными источниками
                log.error("%s: %s", src.title, exc)
                continue
            for vac, city in found:
                if (vac.profession, city) not in tracked:
                    continue
                d = asdict(vac)
                d["salary_rub"] = vac.salary_rub(rates)
                d["target_position"] = vac.profession
                d["target_location"] = city
                raw.append(d)
            if found:
                worked.add(src.name)
    sources = [src for src in sources if not getattr(src, "bulk", False)]

    jobs = []
    for target in targets:
        queries = [q.strip() for q in target["query"].split(";") if q.strip()] or [target["position"]]
        jobs += [(target, src, queries) for src in sources]

    def fetch(job):
        target, src, queries = job
        items = []
        with src.parallel:
            for query in queries:
                try:
                    items += src.search(query, limit, target["location"])
                except Exception as exc:  # один сайт упал - продолжаем с другими
                    log.error("%s / %s: %s", src.title, query, exc)
        return target, src, items

    # Несколько запросов идут одновременно (не больше max_parallel к одному сайту)
    workers = max(1, sum(src.max_parallel for src in sources))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for done, (target, src, items) in enumerate(pool.map(fetch, jobs), 1):
            for v in items:
                d = asdict(v)
                d["salary_rub"] = v.salary_rub(rates)
                d["target_position"] = target["position"]
                d["target_location"] = target["location"]
                raw.append(d)
            if items:
                worked.add(src.name)
            log.info("[%d/%d] %s, %s, %s: собрано %d", done, len(jobs), target["position"],
                     target["location"], src.title, len(items))
    return raw, sorted(worked)


def process(raw, targets, dictionary, our_pay, min_sample):
    """Шаги 2-4. Чистка, нормализация, расчёт показателей, сверка с вилками."""
    normalizer = Normalizer([t["position"] for t in targets], dictionary)
    tracked = {(t["position"], t["location"]) for t in targets}
    dashboard = {(t["position"], t["location"]) for t in targets if t["dashboard"]}
    dropped = {"военная служба": 0, "повтор": 0, "массовые объявления": 0, "ошибка в зарплате": 0,
               "выброс": 0, "без зарплаты": 0}
    used, other, seen = [], [], set()
    records = []  # все найденные вакансии со статусом: «в расчёте» или причина отсева

    def mark(v, status, position=None):
        v["status"] = status
        v["group"] = position or v.get("position") or v["target_position"]
        records.append(v)

    for v in raw:
        # одна и та же вакансия могла найтись по разным запросам
        key = (v["source"], v["external_id"], v["target_location"], v.get("note") and v["target_position"])
        if key in seen:
            continue
        seen.add(key)
        v["experience"] = EXPERIENCE_LEVELS.get(v["experience"], v["experience"])
        if v.get("note"):
            mark(v, v["note"])
            continue
        if filters.is_excluded(v):
            dropped["военная служба"] += 1
            mark(v, "военная служба по контракту")
            continue
        position, method, _score = normalizer.normalize(v["title"], v.get("description") or "")
        if position is None:
            v["reason"] = method or "не совпало с должностями из настроек"
            other.append(v)
            mark(v, "другая профессия" if not method else method)
            continue
        if (position, v["target_location"]) not in tracked:
            v["reason"] = f"«{position}» не отслеживается в локации {v['target_location']}"
            other.append(v)
            mark(v, "должность не отслеживается в этом городе", position)
            continue
        if not location_matches(v["target_location"], v["region"]):
            v["reason"] = "другая локация"
            other.append(v)
            mark(v, "другой город", position)
            continue
        if not v["salary_rub"]:
            dropped["без зарплаты"] += 1
            mark(v, "не указана зарплата", position)
            continue
        if not SALARY_MIN <= v["salary_rub"] <= SALARY_MAX:
            dropped["ошибка в зарплате"] += 1
            mark(v, "ошибка в зарплате", position)
            continue
        v["position"], v["match"] = position, method
        used.append(v)

    # Повторы одного объявления в разных городах и на разных сайтах (в том числе одна вакансия
    # на «Работе России» и на SuperJob)
    unique, keys = [], set()
    for v in used:
        # зарплата сравнивается в рублях: сайты пишут её по-разному («350 000 - 350 000» и «от 350 000»)
        k = (v["position"], v["target_location"], clean(v["employer"]), clean(v["title"]),
             round(v["salary_rub"] or 0, -2))
        if v["employer"] and k in keys:
            dropped["повтор"] += 1
            mark(v, "повтор объявления")
            continue
        keys.add(k)
        unique.append(v)

    groups = {}
    for v in unique:
        groups.setdefault((v["position"], v["target_location"]), []).append(v)

    # Массовые однотипные объявления: одно и то же название от множества разных фирм,
    # которое составляет большую часть выборки и платит заметно иначе, чем остальные
    # вакансии той же должности (обычно формальные вакансии). Считаются одной вакансией.
    for key, items in groups.items():
        titles = Counter(clean(v["title"]) for v in items)
        title, count = titles.most_common(1)[0]
        if count < MASS_MIN or count / len(items) < MASS_SHARE:
            continue
        cluster = [v for v in items if clean(v["title"]) == title]
        rest = [v for v in items if clean(v["title"]) != title]
        if not rest:
            continue
        m_cluster = median(v["salary_rub"] for v in cluster)
        m_rest = median(v["salary_rub"] for v in rest)
        if abs(m_cluster - m_rest) / m_rest < MASS_GAP:
            continue
        cluster.sort(key=lambda v: v["salary_rub"])
        representative = cluster[len(cluster) // 2]
        dropped["массовые объявления"] += len(cluster) - 1
        for v in cluster:
            if v is not representative:
                mark(v, "массовое однотипное объявление")
        log.info("%s, %s: %d однотипных объявлений «%s» посчитаны как одно",
                 key[0], key[1], len(cluster), representative["title"])
        groups[key] = rest + [representative]

    # Выбросы: зарплаты дальше трёх межквартильных размахов от середины
    used = []
    for items in groups.values():
        values = [v["salary_rub"] for v in items]
        q1, q3 = percentile(values, 0.25), percentile(values, 0.75)
        spread = (q3 - q1) * 3 if len(values) >= 8 else None
        for v in items:
            if spread and not (q1 - spread <= v["salary_rub"] <= q3 + spread):
                dropped["выброс"] += 1
                mark(v, "зарплата сильно выше или ниже рынка (выброс)")
            else:
                used.append(v)
                mark(v, IN_CALC)

    # Разбор по каждой строке отчёта: сколько найдено и почему не вошло в расчёт
    funnel = {}
    for v in records:
        funnel.setdefault((v["group"], v["target_location"]), Counter())[v["status"]] += 1

    stats = []
    for target in targets:
        key = (target["position"], target["location"])
        if key in {(s["position"], s["location"]) for s in stats}:
            continue
        items = [v for v in used if (v["position"], v["target_location"]) == key]
        values = [v["salary_rub"] for v in items]
        enough = len(values) >= min_sample
        by_source = {}
        for v in items:
            by_source.setdefault(SOURCE_TITLES.get(v["source"], v["source"]), []).append(v["salary_rub"])
        med = median(values) if enough else None
        pay = our_pay.get((key[0].lower(), key[1].lower()))
        deviation, status = compare(med, pay)
        stats.append({
            "position": key[0], "location": key[1], "count": len(values),
            "median": med,
            "p25": percentile(values, 0.25) if enough else None,
            "p75": percentile(values, 0.75) if enough else None,
            "sources": ", ".join(sorted(by_source)),
            "by_source": "; ".join(f"{name}: {round(median(vals) / 1000)} тыс. ({len(vals)})"
                                   for name, vals in sorted(by_source.items())),
            "our_min": pay.get("min") if pay else None,
            "our_max": pay.get("max") if pay else None,
            "deviation": deviation, "status": status if enough else "мало данных",
            "dashboard": key in dashboard,
            "funnel": dict(funnel.get(key, Counter()).most_common()),
        })
    return {
        "stats": stats, "used": used, "other": other, "records": records,
        "dropped": sum(n for k, n in dropped.items() if k != "без зарплаты"),
        "dropped_detail": dropped,
        "new_synonyms": list(normalizer.new_synonyms.values()),
        "date": date.today(),
    }
