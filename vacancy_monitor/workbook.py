"""Excel-файл мониторинга: настройки, ручные данные и отчёт в одной книге.

Вкладки, которые заполняет человек (программа их только читает):
  «Настройки мониторинга» - должности, локации, параметры сбора
  «Наша зп»               - вилки зарплат банка
  «Словарь должностей»    - соответствия названий (программа дописывает «авто»)

Вкладки, которые программа пересоздаёт при каждом запуске:
  «Отчёт», «Дашборд», «Прочее (не по конфигурации)», «Вакансии»
"""
import os

from openpyxl import Workbook, load_workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.hyperlink import Hyperlink

SETTINGS = "Настройки мониторинга"
OUR_PAY = "Наша зп"  # символ «/» в названии вкладки Excel запрещён
DICTIONARY = "Словарь должностей"
REPORT = "Отчёт"
DASHBOARD = "Дашборд"
OTHER = "Прочее (не по конфигурации)"
VACANCIES = "Вакансии"
SUMMARY = "Сводка"
OUTPUT_SHEETS = [REPORT, SUMMARY, DASHBOARD, OTHER, VACANCIES]
SHEET_ORDER = [REPORT, SUMMARY, DASHBOARD, SETTINGS, OUR_PAY, DICTIONARY, OTHER, VACANCIES]

STATUS_LOW = "ниже рынка"
STATUS_OK = "в вилке"
STATUS_HIGH = "выше рынка"
STATUS_NONE = "нет данных"

HEADER_FILL = PatternFill("solid", fgColor="1F4E78")
HEADER_FONT = Font(bold=True, color="FFFFFF")
INPUT_FILL = PatternFill("solid", fgColor="FFF2CC")
THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
MONEY = '# ##0" ₽"'
PERCENT = '+0.0%;-0.0%;0.0%'

# Параметры сбора: название в Excel -> (ключ, значение по умолчанию, подсказка)
PARAMS = [
    ("Источники", "sources", "trudvsem_full, superjob, hh",
     "через запятую: trudvsem_full - «Работа России», полная выгрузка всех вакансий страны (быстро, "
     "без ограничений); trudvsem - «Работа России», поиск по запросам; superjob - SuperJob; hh - HeadHunter"),
    ("Вакансий с каждого сайта", "limit", 200,
     "на один поисковый запрос в одной локации; SuperJob отдаёт не больше 500"),
    ("Минимум вакансий для расчёта", "min_sample", 5, "если меньше - показатели не считаются"),
    ("Периодичность", "period", "еженедельно", "еженедельно или ежемесячно (для планировщика)"),
]

# (сфера, должность, поисковые запросы через «;», в дашборд для Москвы)
DEFAULT_POSITIONS = [
    # IT
    ("IT", "Python-разработчик", "python; программист python; python developer; django; backend python", "да"),
    ("IT", "Java-разработчик", "java; программист java; java developer", "да"),
    ("IT", "Frontend-разработчик", "frontend; фронтенд разработчик; react; javascript разработчик", "нет"),
    ("IT", "1С-программист", "программист 1с; разработчик 1с", "нет"),
    ("IT", "Веб-разработчик", "веб-разработчик; web разработчик; php разработчик", "нет"),
    ("IT", "Мобильный разработчик", "android разработчик; ios разработчик; мобильный разработчик", "нет"),
    ("IT", "DevOps-инженер", "devops", "нет"),
    ("IT", "Аналитик данных", "аналитик данных; data analyst; BI аналитик", "да"),
    ("IT", "Data Scientist", "data scientist; дата-сайентист; специалист по машинному обучению", "нет"),
    ("IT", "Системный аналитик", "системный аналитик", "да"),
    ("IT", "Бизнес-аналитик", "бизнес-аналитик; бизнес аналитик", "нет"),
    ("IT", "Тестировщик", "тестировщик; QA инженер", "нет"),
    ("IT", "Системный администратор", "системный администратор", "нет"),
    ("IT", "Специалист технической поддержки", "специалист технической поддержки; инженер технической поддержки", "нет"),
    ("IT", "Специалист по информационной безопасности", "информационной безопасности; защите информации", "да"),
    ("IT", "Менеджер проектов", "менеджер проектов; project manager; руководитель проектов", "нет"),
    ("IT", "Продакт-менеджер", "product manager; продакт менеджер; менеджер продукта", "нет"),
    ("IT", "UX/UI-дизайнер", "ux ui дизайнер; дизайнер интерфейсов; продуктовый дизайнер", "нет"),
    # Финансы и банк
    ("Финансы и банк", "Бухгалтер", "бухгалтер", "да"),
    ("Финансы и банк", "Экономист", "экономист", "нет"),
    ("Финансы и банк", "Финансовый аналитик", "финансовый аналитик", "нет"),
    ("Финансы и банк", "Риск-менеджер", "риск-менеджер; специалист по рискам; риск менеджер", "нет"),
    ("Финансы и банк", "Специалист по комплаенсу", "комплаенс; compliance", "нет"),
    ("Финансы и банк", "Андеррайтер", "андеррайтер", "нет"),
    ("Финансы и банк", "Кредитный специалист", "кредитный специалист; кредитный эксперт", "да"),
    ("Финансы и банк", "Специалист по взысканию", "взыскание задолженности; специалист по взысканию", "нет"),
    ("Финансы и банк", "Аудитор", "внутренний аудитор; аудитор банка", "нет"),
    ("Финансы и банк", "Операционист", "операционист", "нет"),
    ("Финансы и банк", "Клиентский менеджер", "клиентский менеджер; менеджер по работе с клиентами", "нет"),
    ("Финансы и банк", "Оператор контакт-центра", "оператор колл-центра; оператор call-центра; оператор контакт-центра", "нет"),
    ("Финансы и банк", "Страховой агент", "страховой агент; агент по страхованию", "нет"),
    # Продажи и торговля
    ("Продажи и торговля", "Менеджер по продажам", "менеджер по продажам", "нет"),
    ("Продажи и торговля", "Продавец-консультант", "продавец-консультант; продавец консультант; продавец", "нет"),
    ("Продажи и торговля", "Кассир", "кассир", "нет"),
    ("Продажи и торговля", "Торговый представитель", "торговый представитель", "нет"),
    ("Продажи и торговля", "Менеджер по закупкам", "менеджер по закупкам; специалист по закупкам", "нет"),
    ("Продажи и торговля", "Мерчандайзер", "мерчандайзер; мерчендайзер", "нет"),
    ("Продажи и торговля", "Администратор магазина", "администратор магазина", "нет"),
    # Офис и управление персоналом
    ("Офис и персонал", "Юрист", "юрист; юрисконсульт", "нет"),
    ("Офис и персонал", "HR-менеджер", "hr менеджер; менеджер по персоналу; специалист по персоналу", "нет"),
    ("Офис и персонал", "Рекрутер", "рекрутер; менеджер по подбору персонала", "нет"),
    ("Офис и персонал", "Специалист по кадрам", "специалист по кадрам; инспектор по кадрам; кадровик", "нет"),
    ("Офис и персонал", "Офис-менеджер", "офис-менеджер; офис менеджер", "нет"),
    ("Офис и персонал", "Секретарь", "секретарь; помощник руководителя", "нет"),
    ("Офис и персонал", "Делопроизводитель", "делопроизводитель", "нет"),
    ("Офис и персонал", "Оператор ПК", "оператор пк; оператор ввода данных", "нет"),
    # Маркетинг и медиа
    ("Маркетинг и медиа", "Маркетолог", "маркетолог; интернет-маркетолог", "нет"),
    ("Маркетинг и медиа", "SMM-специалист", "smm; smm-менеджер", "нет"),
    ("Маркетинг и медиа", "Графический дизайнер", "графический дизайнер", "нет"),
    ("Маркетинг и медиа", "Копирайтер", "копирайтер", "нет"),
    # Транспорт и логистика
    ("Транспорт и логистика", "Водитель", "водитель категории b; водитель категории c; водитель", "нет"),
    ("Транспорт и логистика", "Курьер", "курьер", "нет"),
    ("Транспорт и логистика", "Логист", "логист", "нет"),
    ("Транспорт и логистика", "Кладовщик", "кладовщик", "нет"),
    ("Транспорт и логистика", "Грузчик", "грузчик", "нет"),
    ("Транспорт и логистика", "Комплектовщик", "комплектовщик; сборщик заказов", "нет"),
    # Производство и рабочие профессии
    ("Производство и рабочие", "Электромонтажник", "электромонтажник; электромонтер", "нет"),
    ("Производство и рабочие", "Электрик", "электрик", "нет"),
    ("Производство и рабочие", "Сварщик", "сварщик; электрогазосварщик", "нет"),
    ("Производство и рабочие", "Слесарь", "слесарь", "нет"),
    ("Производство и рабочие", "Токарь", "токарь", "нет"),
    ("Производство и рабочие", "Оператор станков ЧПУ", "оператор чпу; наладчик чпу", "нет"),
    ("Производство и рабочие", "Автомеханик", "автомеханик; автослесарь", "нет"),
    ("Производство и рабочие", "Инженер-конструктор", "инженер-конструктор; инженер конструктор", "нет"),
    ("Производство и рабочие", "Инженер-технолог", "инженер-технолог; технолог", "нет"),
    ("Производство и рабочие", "Мастер участка", "мастер участка; мастер смены", "нет"),
    # Строительство
    ("Строительство", "Инженер ПТО", "инженер пто", "нет"),
    ("Строительство", "Инженер-сметчик", "сметчик; инженер-сметчик", "нет"),
    ("Строительство", "Прораб", "прораб", "нет"),
    ("Строительство", "Инженер-проектировщик", "инженер-проектировщик; проектировщик", "нет"),
    ("Строительство", "Монтажник", "монтажник", "нет"),
    # Медицина
    ("Медицина", "Врач-терапевт", "врач-терапевт; врач терапевт", "нет"),
    ("Медицина", "Врач-педиатр", "врач-педиатр; педиатр", "нет"),
    ("Медицина", "Медицинская сестра", "медицинская сестра; медсестра", "нет"),
    ("Медицина", "Фармацевт", "фармацевт; провизор", "нет"),
    ("Медицина", "Стоматолог", "стоматолог", "нет"),
    # Образование и социальная сфера
    ("Образование", "Учитель", "учитель", "нет"),
    ("Образование", "Воспитатель", "воспитатель", "нет"),
    ("Образование", "Педагог дополнительного образования", "педагог дополнительного образования", "нет"),
    ("Образование", "Психолог", "психолог", "нет"),
    # Сфера услуг
    ("Сфера услуг", "Повар", "повар", "нет"),
    ("Сфера услуг", "Официант", "официант", "нет"),
    ("Сфера услуг", "Бариста", "бариста", "нет"),
    ("Сфера услуг", "Администратор", "администратор ресепшн; администратор салона; администратор гостиницы", "нет"),
    ("Сфера услуг", "Парикмахер", "парикмахер", "нет"),
    ("Сфера услуг", "Уборщик", "уборщик; уборщица; клинер", "нет"),
    ("Сфера услуг", "Охранник", "охранник", "нет"),
]
SPHERE_OF = {name: sphere for sphere, name, _query, _dash in DEFAULT_POSITIONS}
DEFAULT_LOCATIONS = ["Москва", "Санкт-Петербург", "Новосибирск", "Екатеринбург", "Казань", "Нижний Новгород",
                     "Красноярск", "Челябинск", "Самара", "Уфа", "Ростов-на-Дону", "Краснодар", "Омск",
                     "Воронеж", "Пермь", "Волгоград", "Россия"]

DEFAULT_DICTIONARY = [
    # IT
    ("Python developer", "Python-разработчик"),
    ("Разработчик Python", "Python-разработчик"),
    ("Программист Python", "Python-разработчик"),
    ("Django-разработчик", "Python-разработчик"),
    ("Java developer", "Java-разработчик"),
    ("Разработчик Java", "Java-разработчик"),
    ("Программист Java", "Java-разработчик"),
    ("Frontend developer", "Frontend-разработчик"),
    ("Front-end", "Frontend-разработчик"),
    ("Фронтенд-разработчик", "Frontend-разработчик"),
    ("React-разработчик", "Frontend-разработчик"),
    ("JavaScript-разработчик", "Frontend-разработчик"),
    ("Программист 1С", "1С-программист"),
    ("Разработчик 1С", "1С-программист"),
    ("Программист 1C", "1С-программист"),
    ("Разработчик 1C", "1С-программист"),
    ("DevOps engineer", "DevOps-инженер"),
    ("Data analyst", "Аналитик данных"),
    ("Дата-аналитик", "Аналитик данных"),
    ("Специалист по анализу данных", "Аналитик данных"),
    ("BI-аналитик", "Аналитик данных"),
    ("Аналитик BI", "Аналитик данных"),
    ("Data Science", "Data Scientist"),
    ("Дата-сайентист", "Data Scientist"),
    ("Ученый по данным", "Data Scientist"),
    ("ML-инженер", "Data Scientist"),
    ("ML engineer", "Data Scientist"),
    ("Инженер по машинному обучению", "Data Scientist"),
    ("Business analyst", "Бизнес-аналитик"),
    ("System analyst", "Системный аналитик"),
    ("QA-инженер", "Тестировщик"),
    ("QA engineer", "Тестировщик"),
    ("Инженер по тестированию", "Тестировщик"),
    ("Автотестировщик", "Тестировщик"),
    ("Инженер технической поддержки", "Специалист технической поддержки"),
    ("Специалист службы поддержки", "Специалист технической поддержки"),
    ("Инженер по информационной безопасности", "Специалист по информационной безопасности"),
    ("Специалист по ИБ", "Специалист по информационной безопасности"),
    ("Специалист по защите информации", "Специалист по информационной безопасности"),
    ("Инженер по защите информации", "Специалист по информационной безопасности"),
    ("Аналитик информационной безопасности", "Специалист по информационной безопасности"),
    ("Project manager", "Менеджер проектов"),
    ("Руководитель проектов", "Менеджер проектов"),
    ("Руководитель проекта", "Менеджер проектов"),
    ("Product manager", "Продакт-менеджер"),
    ("Менеджер продукта", "Продакт-менеджер"),
    ("UX/UI дизайнер", "UX/UI-дизайнер"),
    ("UI/UX дизайнер", "UX/UI-дизайнер"),
    ("Дизайнер интерфейсов", "UX/UI-дизайнер"),
    ("Продуктовый дизайнер", "UX/UI-дизайнер"),
    # Финансы и банк
    ("Главный бухгалтер", "не учитывать"),
    ("Специалист по рискам", "Риск-менеджер"),
    ("Риск-аналитик", "Риск-менеджер"),
    ("Compliance officer", "Специалист по комплаенсу"),
    ("Комплаенс-офицер", "Специалист по комплаенсу"),
    ("Комплаенс-менеджер", "Специалист по комплаенсу"),
    ("Кредитный эксперт", "Кредитный специалист"),
    ("Кредитный менеджер", "Кредитный специалист"),
    ("Специалист по взысканию задолженности", "Специалист по взысканию"),
    ("Специалист по работе с просроченной задолженностью", "Специалист по взысканию"),
    ("Коллектор", "Специалист по взысканию"),
    ("Специалист по работе с проблемной задолженностью", "Специалист по взысканию"),
    ("Внутренний аудитор", "Аудитор"),
    ("Кассир-операционист", "Операционист"),
    ("Менеджер по работе с клиентами", "Клиентский менеджер"),
    ("Персональный менеджер", "Клиентский менеджер"),
    ("Оператор call-центра", "Оператор контакт-центра"),
    ("Оператор колл-центра", "Оператор контакт-центра"),
    ("Специалист контакт-центра", "Оператор контакт-центра"),
    # Общие функции
    ("Помощник юриста", "не учитывать"),
    ("Юрисконсульт", "Юрист"),
    ("Менеджер по подбору персонала", "Рекрутер"),
    ("Специалист по подбору персонала", "Рекрутер"),
    ("Recruiter", "Рекрутер"),
    ("Менеджер по персоналу", "HR-менеджер"),
    ("Специалист по персоналу", "HR-менеджер"),
    ("HR business partner", "HR-менеджер"),
    ("Интернет-маркетолог", "Маркетолог"),
    ("SMM-менеджер", "SMM-специалист"),
    ("Специалист по SMM", "SMM-специалист"),
    ("PHP-разработчик", "Веб-разработчик"),
    ("Web-разработчик", "Веб-разработчик"),
    ("Android-разработчик", "Мобильный разработчик"),
    ("iOS-разработчик", "Мобильный разработчик"),
    ("Продавец кассир", "Продавец-консультант"),
    ("Продавец", "Продавец-консультант"),
    ("Технолог", "Инженер-технолог"),
    ("Продавец-кассир", "Продавец-консультант"),
    ("Кассир-консультант", "Кассир"),
    ("Специалист по закупкам", "Менеджер по закупкам"),
    ("Мерчендайзер", "Мерчандайзер"),
    ("Инспектор по кадрам", "Специалист по кадрам"),
    ("Помощник руководителя", "Секретарь"),
    ("Оператор ввода данных", "Оператор ПК"),
    ("Сборщик заказов", "Комплектовщик"),
    ("Электромонтер", "Электромонтажник"),
    ("Электрогазосварщик", "Сварщик"),
    ("Автослесарь", "Автомеханик"),
    ("Наладчик станков с ЧПУ", "Оператор станков ЧПУ"),
    ("Оператор ЧПУ", "Оператор станков ЧПУ"),
    ("Мастер смены", "Мастер участка"),
    ("Проектировщик", "Инженер-проектировщик"),
    ("Сметчик", "Инженер-сметчик"),
    ("Медсестра", "Медицинская сестра"),
    ("Медицинский брат", "Медицинская сестра"),
    ("Провизор", "Фармацевт"),
    ("Врач-стоматолог", "Стоматолог"),
    ("Педиатр", "Врач-педиатр"),
    ("Уборщица", "Уборщик"),
    ("Клинер", "Уборщик"),
    ("Агент по страхованию", "Страховой агент"),
    ("Специалист по маркетингу", "Маркетолог"),
    ("Менеджер по маркетингу", "Маркетолог"),
]


SOURCE_NAMES = {"hh": "HeadHunter", "trudvsem": "Работа России", "superjob": "SuperJob"}


def _funnel_text(funnel):
    total = sum(funnel.values())
    if not total:
        return ""
    parts = [f"в расчёте {funnel.get('в расчёте', 0)}"]
    parts += [f"{reason} {n}" for reason, n in sorted(funnel.items(), key=lambda x: -x[1]) if reason != "в расчёте"]
    return f"найдено {total}: " + "; ".join(parts)


def _url(v):
    """Ссылка на вакансию на сайте-источнике."""
    url = v.get("url") or ""
    return ("открыть на сайте", url) if url.startswith("http") else ("нет ссылки", None)


class WorkbookLocked(Exception):
    pass


def _header(ws, row, titles, widths=None):
    for col, title in enumerate(titles, 1):
        cell = ws.cell(row=row, column=col, value=title)
        cell.fill, cell.font, cell.border = HEADER_FILL, HEADER_FONT, BORDER
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    if widths:
        for col, width in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(col)].width = width


def _note(ws, cell, text):
    ws[cell] = text
    ws[cell].font = Font(italic=True, color="7F7F7F")


def _build_user_sheets(wb, settings_rows, params, pay_rows, dict_rows):
    """Вкладки, которые заполняет человек: настройки, вилки банка, словарь."""
    ws = wb.create_sheet(SETTINGS)
    _header(ws, 1, ["Должность", "Поисковый запрос", "Локация", "Включено", "В дашборд"],
            [42, 32, 20, 11, 11])
    for r, values in enumerate(settings_rows, 2):
        for c, value in enumerate(values, 1):
            ws.cell(row=r, column=c, value=value).fill = INPUT_FILL
    yes_no = DataValidation(type="list", formula1='"да,нет"', allow_blank=True)
    ws.add_data_validation(yes_no)
    yes_no.add(f"D2:E{max(500, len(settings_rows) + 200)}")
    for col, title in ((7, "Параметр"), (8, "Значение"), (9, "Подсказка")):
        c = ws.cell(row=1, column=col, value=title)
        c.fill, c.font, c.border = HEADER_FILL, HEADER_FONT, BORDER
    ws.column_dimensions["G"].width = 30
    ws.column_dimensions["H"].width = 26
    ws.column_dimensions["I"].width = 60
    for i, (title, key, _default, hint) in enumerate(PARAMS, 2):
        ws.cell(row=i, column=7, value=title)
        ws.cell(row=i, column=8, value=params.get(key, _default)).fill = INPUT_FILL
        ws.cell(row=i, column=9, value=hint).font = Font(color="7F7F7F")
    _note(ws, "G8", "Жёлтые ячейки можно менять. Одна строка слева - одна должность в одной локации.")
    _note(ws, "G9", "Локация «Россия» - поиск по всей стране. Поисковый запрос можно не заполнять.")
    _note(ws, "G10", "Несколько запросов для одной должности пишутся через точку с запятой: «python; программист python».")
    ws.freeze_panes = "A2"

    ws = wb.create_sheet(OUR_PAY)
    _header(ws, 1, ["Должность", "Локация", "Вилка мин, ₽", "Вилка макс, ₽", "Дата обновления"],
            [42, 20, 16, 16, 18])
    _note(ws, "G1", "Заполняется вручную. Названия должностей - как в «Настройках мониторинга».")
    _note(ws, "G2", "Строки примера замените цифрами банка.")
    for r, values in enumerate(pay_rows, 2):
        for c, value in enumerate(values, 1):
            cell = ws.cell(row=r, column=c, value=value)
            cell.fill = INPUT_FILL
            if c in (3, 4):
                cell.number_format = MONEY
            elif c == 5 and value:
                cell.number_format = "DD.MM.YYYY"
    ws.freeze_panes = "A2"

    ws = wb.create_sheet(DICTIONARY)
    _header(ws, 1, ["Название в вакансиях", "Единая должность", "Добавлено"], [45, 42, 26])
    for r, (synonym, position, added) in enumerate(dict_rows, 2):
        ws.cell(row=r, column=1, value=synonym).fill = INPUT_FILL
        ws.cell(row=r, column=2, value=position).fill = INPUT_FILL
        ws.cell(row=r, column=3, value=added)
    _note(ws, "E1", "Если название вакансии содержит фразу из столбца A, должность берётся из столбца B.")
    _note(ws, "E2", "«не учитывать» в столбце B - такие вакансии попадут в «Прочее».")
    _note(ws, "E3", "Строки «авто (проверить)» добавила программа. Это подсказки, правилами они не являются.")
    _note(ws, "E4", "Если соответствие верное - замените в столбце C «авто (проверить)» на «проверено».")
    _note(ws, "E5", "Если неверное - исправьте должность в столбце B или напишите «не учитывать», и тоже поставьте «проверено».")
    ws.auto_filter.ref = f"A1:C{len(dict_rows) + 1}"
    ws.freeze_panes = "A2"


def create_template(path):
    settings_rows = []
    for location in DEFAULT_LOCATIONS:
        for _sphere, name, query, dash in DEFAULT_POSITIONS:
            settings_rows.append([name, query, location, "да", dash if location == DEFAULT_LOCATIONS[0] else "нет"])
    pay_rows = [("Аналитик данных", "Москва", 150000, 220000, None),
                ("Бухгалтер", "Москва", 80000, 110000, None),
                ("Операционист", "Москва", 55000, 70000, None)]
    dict_rows = [(synonym, position, "вручную") for synonym, position in DEFAULT_DICTIONARY]
    wb = Workbook()
    wb.remove(wb.active)
    _build_user_sheets(wb, settings_rows, {}, pay_rows, dict_rows)
    save(wb, path)


def read_user_sheets(path):
    """Содержимое вкладок, которые заполняет человек (быстрое чтение без отчётных вкладок)."""
    wb = load_workbook(path, read_only=True)
    try:
        for name in (SETTINGS, OUR_PAY, DICTIONARY):
            if name not in wb.sheetnames:
                raise ValueError(f"В файле {path} нет вкладки «{name}». Создайте новый файл командой init")
        settings_rows, params = [], {}
        keys = {title.lower(): key for title, key, _d, _h in PARAMS}
        for row in wb[SETTINGS].iter_rows(min_row=2, max_col=8, values_only=True):
            row = list(row) + [None] * (8 - len(row))
            if _text(row[0]):
                settings_rows.append(row[:5])
            key = keys.get(_text(row[6]).lower())
            if key and row[7] not in (None, ""):
                params[key] = row[7]
        pay_rows = [list(r)[:5] for r in wb[OUR_PAY].iter_rows(min_row=2, max_col=5, values_only=True)
                    if r and _text(r[0])]
        dict_rows = [tuple((list(r) + [None, None, None])[:3])
                     for r in wb[DICTIONARY].iter_rows(min_row=2, max_col=3, values_only=True)
                     if r and _text(r[0])]
    finally:
        wb.close()
    return settings_rows, params, pay_rows, dict_rows


def save(wb, path):
    for i, name in enumerate([n for n in SHEET_ORDER if n in wb.sheetnames]):
        wb.move_sheet(name, offset=i - wb.sheetnames.index(name))
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    try:
        wb.save(path)
    except PermissionError as exc:
        raise WorkbookLocked(f"Не удалось сохранить {path}: закройте файл в Excel и запустите снова") from exc


def _text(value):
    return str(value).strip() if value is not None else ""


def _number(value):
    if value in (None, ""):
        return None
    try:
        return float(str(value).replace(" ", "").replace("\xa0", "").replace(",", "."))
    except ValueError:
        return None


def _yes(value, default=True):
    text = _text(value).lower()
    if not text:
        return default
    return text in ("да", "yes", "1", "+", "true", "вкл")


def read_config(path):
    settings_rows, raw_params, pay_rows, dict_rows = read_user_sheets(path)
    all_targets = []
    for name, query, location, enabled, dash in settings_rows:
        all_targets.append({
            "position": _text(name),
            "query": _text(query) or _text(name),
            "location": _text(location) or "Россия",
            "dashboard": _yes(dash, default=False),
            "enabled": _yes(enabled),
        })
    targets = [t for t in all_targets if t["enabled"]]
    params = {key: default for _title, key, default, _hint in PARAMS}
    params.update(raw_params)
    params["sources"] = [s.strip().lower() for s in str(params["sources"]).split(",") if s.strip()]
    for key in ("limit", "min_sample"):
        params[key] = int(_number(params[key]) or 0) or dict((k, d) for _t, k, d, _h in PARAMS)[key]

    our_pay = {}
    for name, location, low, high, updated in pay_rows:
        if _text(name):
            our_pay[(_text(name).lower(), (_text(location) or "Россия").lower())] = {
                "min": _number(low), "max": _number(high), "updated": updated,
            }

    # Непроверенные строки «авто» - только подсказки, правилами не являются
    dictionary = []
    for row in dict_rows:
        if _text(row[0]) and _text(row[1]) and not _text(row[2]).lower().startswith("авто"):
            dictionary.append((_text(row[0]), _text(row[1])))

    return {"targets": targets, "all_targets": all_targets, "params": params, "our_pay": our_pay,
            "dictionary": dictionary}


def read_settings_rows(path):
    """Строки «Настроек мониторинга»: (должность, локация, включено)."""
    return [(_text(r[0]), _text(r[2]) or "Россия", _yes(r[3])) for r in read_user_sheets(path)[0]]


def compare(median, pay):
    """Сравнение медианы рынка с вилкой банка: (отклонение, статус)."""
    if not median or not pay or not (pay.get("min") or pay.get("max")):
        return None, STATUS_NONE if median else ""
    low = pay.get("min") or pay.get("max")
    high = pay.get("max") or pay.get("min")
    deviation = ((low + high) / 2 - median) / median
    if median > high:
        status = STATUS_LOW      # рынок платит больше верхней границы нашей вилки
    elif median < low:
        status = STATUS_HIGH     # рынок платит меньше нижней границы нашей вилки
    else:
        status = STATUS_OK
    return deviation, status


LINK_FONT = Font(color="0563C1", underline="single")


def _table(ws, titles, rows, widths, money_cols=(), percent_cols=(), date_cols=(), link_cols=()):
    _header(ws, 1, titles, widths)
    big = len(rows) > 5000  # в больших таблицах без рамок у каждой ячейки: так файл пишется в разы быстрее
    for r, values in enumerate(rows, 2):
        for c, value in enumerate(values, 1):
            if c in link_cols and isinstance(value, tuple):
                text, target = value          # (текст, адрес) - кликабельная ссылка
                cell = ws.cell(row=r, column=c, value=text)
                if target and target.startswith("#"):  # ссылка внутри файла
                    cell.hyperlink = Hyperlink(ref=cell.coordinate, location=target[1:])
                    cell.font = LINK_FONT
                elif target:
                    cell.hyperlink, cell.font = target, LINK_FONT
                if not big:
                    cell.border = BORDER
                continue
            cell = ws.cell(row=r, column=c, value=value)
            if not big:
                cell.border = BORDER
            if c in money_cols:
                cell.number_format = MONEY
            elif c in percent_cols:
                cell.number_format = PERCENT
            elif c in date_cols:
                cell.number_format = "DD.MM.YYYY"
    last = get_column_letter(len(titles))
    ws.auto_filter.ref = f"A1:{last}{max(1, len(rows) + 1)}"
    ws.freeze_panes = "A2"


def write_report(path, result, history, new_synonyms, enabled=None):
    """Собирает файл заново: вкладки человека переносятся из старого файла, отчётные создаются.
    enabled - (должности, города), выбранные в окне программы: сохраняются в «Включено»."""
    settings_rows, params, pay_rows, dict_rows = read_user_sheets(path)
    if enabled:
        positions, locations = enabled
        for row in settings_rows:
            location = _text(row[2]) or "Россия"
            row[3] = "да" if _text(row[0]) in positions and location in locations else "нет"
    if new_synonyms:
        existing = {_text(r[0]).lower() for r in dict_rows}
        for title, position in new_synonyms:
            if title.lower() not in existing:
                dict_rows.append((title, position, f"авто (проверить) {result['date']:%d.%m.%Y}"))
                existing.add(title.lower())
    wb = Workbook()
    wb.remove(wb.active)
    _build_user_sheets(wb, settings_rows, params, pay_rows, dict_rows)

    # «Вакансии» - всё, что вошло в расчёт, сгруппировано как в отчёте
    order = {(st["position"], st["location"]): i for i, st in enumerate(result["stats"])}
    used = sorted(result["used"], key=lambda v: (order.get((v["position"], v["target_location"]), 10**6),
                                                 -(v["salary_rub"] or 0)))
    first_row = {}
    for i, v in enumerate(used, 2):
        first_row.setdefault((v["position"], v["target_location"]), i)

    # «Отчёт»
    ws = wb.create_sheet(REPORT)
    rows = []
    for s in result["stats"]:
        row = first_row.get((s["position"], s["location"]))
        link = (f"открыть ({s['count']})", f"#'{VACANCIES}'!A{row}") if row else ("—", None)
        rows.append([
            s["position"], s["location"], s["median"], s["p25"], s["p75"], s["count"],
            s["sources"], s["by_source"], result["date"], s["our_min"], s["our_max"],
            s["deviation"], s["status"], link, _funnel_text(s.get("funnel") or {}),
        ])
    _table(ws, ["Должность", "Локация", "Медиана", "25 перцентиль", "75 перцентиль",
                "Вакансий с з/п", "Источник", "Медиана по источникам", "Дата актуальности",
                "Наша вилка мин", "Наша вилка макс", "Отклонение (наша з/п от медианы)", "Статус",
                "Вакансии", "Разбор: найдено и почему отсеяно"],
           rows, [36, 16, 13, 13, 13, 10, 22, 34, 13, 13, 13, 16, 14, 14, 70],
           money_cols=(3, 4, 5, 10, 11), percent_cols=(12,), date_cols=(9,), link_cols=(14,))
    n = len(rows) + 1
    for status, color in ((STATUS_LOW, "F8CBAD"), (STATUS_OK, "C6EFCE"), (STATUS_HIGH, "BDD7EE")):
        ws.conditional_formatting.add(
            f"M2:M{n}", CellIsRule(operator="equal", formula=[f'"{status}"'],
                                   fill=PatternFill("solid", fgColor=color)))

    # «Прочее (не по конфигурации)»
    ws = wb.create_sheet(OTHER)
    _table(ws, ["Название вакансии", "Искали как", "Локация поиска", "Регион вакансии", "Зарплата",
                "Работодатель", "Источник", "Причина", "Ссылка на вакансию"],
           [[v["title"], v["target_position"], v["target_location"], v["region"], v["salary_rub"],
             v["employer"], SOURCE_NAMES.get(v["source"], v["source"]), v["reason"], _url(v)]
            for v in result["other"]],
           [45, 30, 16, 22, 13, 30, 14, 30, 20], money_cols=(5,), link_cols=(9,))

    # «Вакансии» - всё, что вошло в расчёт, для проверки
    ws = wb.create_sheet(VACANCIES)
    _table(ws, ["Должность", "Локация", "Название вакансии", "Как определена должность", "Зарплата",
                "От", "До", "Работодатель", "Регион", "Опыт", "Источник", "Ссылка на вакансию"],
           [[v["position"], v["target_location"], v["title"], v["match"], v["salary_rub"],
             v["salary_from"], v["salary_to"], v["employer"], v["region"], v["experience"],
             SOURCE_NAMES.get(v["source"], v["source"]), _url(v)] for v in used],
           [32, 14, 45, 16, 13, 11, 11, 30, 22, 14, 14, 20], money_cols=(5,), link_cols=(12,))

    _write_summary(wb.create_sheet(SUMMARY), result)
    _write_dashboard(wb.create_sheet(DASHBOARD), result, history)

    save(wb, path)


def _write_dashboard(ws, result, history):
    ws.column_dimensions["A"].width = 40
    for col in "BCDEFGHIJKLM":
        ws.column_dimensions[col].width = 15
    ws["A1"] = "Мониторинг уровня заработных плат"
    ws["A1"].font = Font(bold=True, size=16)
    ws["A2"] = (f"Дата актуальности: {result['date']:%d.%m.%Y} · источники: {', '.join(result['sources'])}"
                f" · вакансий в расчёте: {len({(v['source'], v['external_id']) for v in result['used']})}"
                f" · отсеяно ошибок и дублей: {result['dropped']}")
    ws["A2"].font = Font(color="7F7F7F")

    stats = result["stats"]
    counts = {s: sum(1 for x in stats if x["status"] == s) for s in (STATUS_LOW, STATUS_OK, STATUS_HIGH)}
    kpis = [("Позиций в отчёте", len(stats)), ("Ниже рынка", counts[STATUS_LOW]),
            ("В вилке", counts[STATUS_OK]), ("Выше рынка", counts[STATUS_HIGH])]
    for col, (title, value) in zip((1, 3, 5, 7), kpis):
        ws.cell(row=4, column=col, value=title).font = Font(color="7F7F7F")
        ws.cell(row=5, column=col, value=value).font = Font(bold=True, size=18)

    # Текущая медиана рынка и наша вилка по ролям для дашборда
    roles = [s for s in stats if s["dashboard"] and s["median"]]
    ws["A7"] = "Рынок и наша вилка (роли из «Настроек мониторинга»)"
    ws["A7"].font = Font(bold=True, size=13)
    _header_row(ws, 8, ["Роль", "25 перцентиль", "Медиана", "75 перцентиль", "Наша вилка мин",
                        "Наша вилка макс", "Статус"])
    for r, s in enumerate(roles, 9):
        values = [f"{s['position']} ({s['location']})", s["p25"], s["median"], s["p75"],
                  s["our_min"], s["our_max"], s["status"]]
        for c, value in enumerate(values, 1):
            cell = ws.cell(row=r, column=c, value=value)
            cell.border = BORDER
            if 2 <= c <= 6:
                cell.number_format = MONEY
    end = 8 + len(roles)
    if roles:
        chart = BarChart()
        chart.title = "Медиана рынка и наша вилка"
        chart.y_axis.title = "₽"
        chart.height, chart.width = 11, 24
        chart.add_data(Reference(ws, min_col=3, max_col=3, min_row=8, max_row=end), titles_from_data=True)
        chart.add_data(Reference(ws, min_col=5, max_col=6, min_row=8, max_row=end), titles_from_data=True)
        chart.set_categories(Reference(ws, min_col=1, min_row=9, max_row=end))
        ws.add_chart(chart, f"I{8}")

    # Динамика медианы по ролям: роли по строкам, замеры по столбцам
    start = max(end + 3, 27)
    ws.cell(row=start, column=1, value="Динамика медианы зарплаты по ролям").font = Font(bold=True, size=13)
    role_keys = [(s["position"], s["location"]) for s in roles]
    dates = sorted({h["date"] for h in history})
    _header_row(ws, start + 1, ["Роль"] + [d.strftime("%d.%m.%Y") for d in dates])
    by_key = {(h["date"], h["position"], h["location"]): h["median"] for h in history}
    for r, key in enumerate(role_keys, start + 2):
        ws.cell(row=r, column=1, value=f"{key[0]} ({key[1]})").border = BORDER
        for c, day in enumerate(dates, 2):
            cell = ws.cell(row=r, column=c, value=by_key.get((day, *key)))
            cell.number_format, cell.border = MONEY, BORDER
    last_row = start + 1 + len(role_keys)
    if role_keys and dates:
        chart = LineChart()
        chart.title = "Медиана по замерам"
        chart.y_axis.title = "₽"
        chart.height, chart.width = 10, 26
        chart.add_data(Reference(ws, min_col=1, max_col=1 + len(dates), min_row=start + 2, max_row=last_row),
                       from_rows=True, titles_from_data=True)
        chart.set_categories(Reference(ws, min_col=2, max_col=1 + len(dates), min_row=start + 1))
        ws.add_chart(chart, f"A{last_row + 6}")
        if len(dates) < 2:
            ws.cell(row=last_row + 1, column=1,
                    value="Линии появятся после второго замера").font = Font(italic=True, color="7F7F7F")


def _write_summary(ws, result):
    """Сколько вакансий собрано с каждого сайта и что с ними стало."""
    from collections import Counter

    raw = result.get("raw", [])
    collected = Counter(v["source"] for v in raw)
    unique = Counter(src for src, _id in {(v["source"], v["external_id"]) for v in raw})
    # одна вакансия может входить в несколько строк (например, «Москва» и «Россия») - считаем один раз
    used = Counter(src for src, _id in {(v["source"], v["external_id"]) for v in result["used"]})
    other = Counter(src for src, _id in {(v["source"], v["external_id"]) for v in result["other"]})
    with_salary = Counter(src for src, _id in {(v["source"], v["external_id"]) for v in raw
                                               if v.get("salary_rub")})

    ws["A1"] = "Сводка по сбору"
    ws["A1"].font = Font(bold=True, size=16)
    ws["A2"] = f"Дата: {result['date']:%d.%m.%Y}"
    ws["A2"].font = Font(color="7F7F7F")
    for col, width in zip("ABCDEFG", (36, 16, 16, 16, 16, 18, 16)):
        ws.column_dimensions[col].width = width

    # По сайтам
    ws["A4"] = "По сайтам"
    ws["A4"].font = Font(bold=True, size=13)
    _header_row(ws, 5, ["Сайт", "Найдено по всем запросам", "Уникальных вакансий", "С зарплатой",
                        "В расчёте", "В «Прочее»", "Доля в расчёте"])
    ws.row_dimensions[5].height = 32
    row = 6
    for source in sorted(collected, key=lambda k: -collected[k]):
        values = [SOURCE_NAMES.get(source, source), collected[source], unique[source], with_salary[source],
                  used[source], other[source], used[source] / unique[source] if unique[source] else 0]
        for c, value in enumerate(values, 1):
            cell = ws.cell(row=row, column=c, value=value)
            cell.border = BORDER
            if c == 7:
                cell.number_format = "0%"
        row += 1
    total = [sum(collected.values()), sum(unique.values()), sum(with_salary.values()),
             sum(used.values()), sum(other.values())]
    for c, value in enumerate(["Всего", *total, total[3] / total[1] if total[1] else 0], 1):
        cell = ws.cell(row=row, column=c, value=value)
        cell.font, cell.border = Font(bold=True), BORDER
        if c == 7:
            cell.number_format = "0%"

    # Что отсеяно
    row += 2
    ws.cell(row=row, column=1, value="Что отсеяно при чистке").font = Font(bold=True, size=13)
    _header_row(ws, row + 1, ["Причина", "Вакансий"])
    row += 2
    for reason, count in result.get("dropped_detail", {}).items():
        ws.cell(row=row, column=1, value=reason).border = BORDER
        ws.cell(row=row, column=2, value=count).border = BORDER
        row += 1
    reasons = Counter("должность не отслеживается в этой локации" if v["reason"].startswith("«") else v["reason"]
                      for v in result["other"])
    for reason, count in reasons.most_common():
        ws.cell(row=row, column=1, value=f"в «Прочее»: {reason}").border = BORDER
        ws.cell(row=row, column=2, value=count).border = BORDER
        row += 1

    # По должностям
    row += 1
    ws.cell(row=row, column=1, value="По должностям (все локации)").font = Font(bold=True, size=13)
    _header_row(ws, row + 1, ["Должность", "Собрано по запросам", "В расчёте", "В «Прочее»"])
    row += 2
    by_target = Counter(v["target_position"] for v in raw)
    by_used = Counter(v["position"] for v in result["used"])
    by_other = Counter(v["target_position"] for v in result["other"])
    start = row
    for position in dict.fromkeys(s["position"] for s in result["stats"]):
        for c, value in enumerate([position, by_target[position], by_used[position], by_other[position]], 1):
            ws.cell(row=row, column=c, value=value).border = BORDER
        row += 1
    if row > start:
        ws.auto_filter.ref = f"A{start - 1}:D{row - 1}"


def _header_row(ws, row, titles):
    for c, title in enumerate(titles, 1):
        cell = ws.cell(row=row, column=c, value=title)
        cell.fill, cell.font, cell.border = HEADER_FILL, HEADER_FONT, BORDER
        cell.alignment = Alignment(wrap_text=True, vertical="center")
