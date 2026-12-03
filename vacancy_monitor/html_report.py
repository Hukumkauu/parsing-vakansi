"""Отчёт-страница: открывается в браузере одним файлом, без сервера.

Сверху общие показатели и рейтинги, затем «Подбор»: человек выбирает
профессию и город, нажимает «Показать» и видит рыночную зарплату, вилку
банка и список вакансий со ссылками на сайты.
"""
import html
import json
import os
from collections import Counter, defaultdict
from statistics import median

from .workbook import SPHERE_OF  # сферы берутся из каталога должностей по умолчанию

SOURCE_NAMES = {"hh": "HeadHunter", "trudvsem": "Работа России", "superjob": "SuperJob"}

SPHERES = list(dict.fromkeys(SPHERE_OF.values()))


def esc(value):
    return html.escape(str(value if value is not None else ""))


def money(value):
    if not value:
        return "—"
    return f"{round(value / 1000):,}".replace(",", " ") + " тыс. ₽"


def _int(n):
    return f"{n:,}".replace(",", " ")


def bar(value, maximum, label):
    width = 0 if not maximum or not value else max(2, round(value / maximum * 100))
    return f'<div class="bar"><div class="fill" style="width:{width}%"></div><span>{esc(label)}</span></div>'


CSS = """
:root{--bg:#f6f7fb;--card:#fff;--text:#1d2433;--muted:#6b7385;--line:#e3e6ee;
--accent:#3b6ef5;--accent-soft:#dfe7fe;--low:#c8372d;--ok:#1a8f4c;--high:#2f6db5}
@media (prefers-color-scheme:dark){:root{--bg:#12151c;--card:#1b1f29;--text:#e7e9ef;
--muted:#99a0b0;--line:#2c3240;--accent:#7b9dff;--accent-soft:#27324f;--low:#f0786e;--ok:#4cc27f;--high:#7fb0f0}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
.wrap{max-width:1180px;margin:0 auto;padding:24px 16px 60px}
h1{font-size:28px;margin:0 0 4px}h2{font-size:21px;margin:36px 0 12px}h3{margin:0 0 8px;font-size:18px}
.muted{color:var(--muted)}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin-top:20px}
.kpi,.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.kpi b{display:block;font-size:24px}.small{font-size:12px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:14px}
ol.list{margin:4px 0;padding-left:22px}
.table-wrap{overflow-x:auto;background:var(--card);border:1px solid var(--line);border-radius:12px}
table{border-collapse:collapse;width:100%;min-width:720px}
th,td{padding:8px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
th{font-size:13px;color:var(--muted);user-select:none;white-space:nowrap;background:var(--card)}
table.sortable th{cursor:pointer}table.sortable th:hover{color:var(--text)}
td.num{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
tr:last-child td{border-bottom:0}
.bar{position:relative;background:var(--accent-soft);border-radius:6px;height:22px;min-width:110px;overflow:hidden}
.bar .fill{position:absolute;inset:0 auto 0 0;background:var(--accent);opacity:.75}
.bar span{position:relative;padding:0 8px;font-size:13px;line-height:22px;white-space:nowrap}
.picker{display:flex;flex-wrap:wrap;gap:10px;align-items:end}
.picker label{display:flex;flex-direction:column;font-size:13px;color:var(--muted);gap:4px}
select,button.go{font:inherit;padding:8px 10px;border-radius:8px;border:1px solid var(--line);background:var(--card);color:var(--text);min-width:220px}
button.go{background:var(--accent);color:#fff;border-color:var(--accent);cursor:pointer;min-width:140px;font-weight:600}
.result{margin-top:16px}
.big{font-size:30px;font-weight:700}
.status{display:inline-block;border-radius:999px;padding:2px 10px;font-size:13px;font-weight:600;color:#fff}
.st-low{background:var(--low)}.st-ok{background:var(--ok)}.st-high{background:var(--high)}.st-none{background:var(--muted)}
.range{position:relative;height:14px;background:var(--accent-soft);border-radius:7px;margin:12px 0 4px}
.range .iqr{position:absolute;top:0;bottom:0;background:var(--accent);opacity:.6;border-radius:7px}
.range .med{position:absolute;top:-4px;bottom:-4px;width:3px;background:var(--text)}
.range .ours{position:absolute;top:3px;bottom:3px;border:2px solid var(--ok);border-radius:4px}
.filters{display:flex;flex-wrap:wrap;gap:8px;margin:8px 0 14px}
.filters button{border:1px solid var(--line);background:var(--card);color:var(--text);border-radius:999px;padding:4px 12px;cursor:pointer;font:inherit;font-size:14px}
.filters button.on{background:var(--accent);color:#fff;border-color:var(--accent)}
a{color:var(--accent)}
.note{font-size:13px;color:var(--muted);margin-top:6px}
.why{position:relative;display:inline-block;margin-left:6px;width:18px;height:18px;line-height:18px;text-align:center;
border-radius:50%;background:var(--accent-soft);color:var(--accent);font-size:12px;font-weight:700;cursor:help}
.why .tip{display:none;position:absolute;right:0;top:22px;z-index:5;width:340px;text-align:left;white-space:normal;
background:var(--card);color:var(--text);border:1px solid var(--line);border-radius:10px;padding:10px 12px;
box-shadow:0 8px 24px rgba(0,0,0,.25);font-weight:400;font-size:13px;line-height:1.45}
.why:hover .tip,.why:focus .tip{display:block}
.tip .ok{color:var(--ok)}.tip .no{color:var(--low)}
ul.funnel{list-style:none;padding:0;margin:6px 0}ul.funnel li{margin:2px 0}
.ok{color:var(--ok)}.no{color:var(--low)}
.vfilters{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0}
.vfilters select,.vfilters input{font:inherit;padding:6px 8px;border-radius:8px;border:1px solid var(--line);background:var(--card);color:var(--text)}
.pager{display:flex;gap:8px;align-items:center;margin:10px 0}
.pager button{font:inherit;padding:4px 12px;border-radius:8px;border:1px solid var(--line);background:var(--card);color:var(--text);cursor:pointer}
@media (max-width:480px){select,button.go{min-width:100%}.picker label{width:100%}}
"""

JS = r"""
const DATA = JSON.parse(document.getElementById('data').textContent);
const pos = document.getElementById('pos'), loc = document.getElementById('loc');
const out = document.getElementById('result');
const fmt = v => v ? Math.round(v / 1000).toLocaleString('ru-RU') + ' тыс. ₽' : '—';
function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; }
function fillLocations() {
  loc.innerHTML = '';
  const items = DATA.rows.filter(r => r.position === pos.value);
  for (const r of items) { const o = el('option', '', r.location + (r.median ? '' : ' (мало данных)')); o.value = r.location; loc.appendChild(o); }
}
function show() {
  const r = DATA.rows.find(x => x.position === pos.value && x.location === loc.value);
  out.innerHTML = '';
  if (!r) return;
  const card = el('div', 'card');
  card.appendChild(el('h3', '', r.position + ', ' + r.location));
  if (r.median) {
    card.appendChild(el('div', 'muted', 'Медиана рыночной зарплаты'));
    card.appendChild(el('div', 'big', fmt(r.median)));
    card.appendChild(el('div', '', 'Половина вакансий платит от ' + fmt(r.p25) + ' до ' + fmt(r.p75)));
    const lo = Math.min(r.p25, r.our_min || r.p25) * 0.9, hi = Math.max(r.p75, r.our_max || r.p75) * 1.1;
    const pct = v => ((v - lo) / (hi - lo) * 100).toFixed(1) + '%';
    const range = el('div', 'range');
    const iqr = el('div', 'iqr'); iqr.style.left = pct(r.p25); iqr.style.width = `calc(${pct(r.p75)} - ${pct(r.p25)})`; range.appendChild(iqr);
    if (r.our_min && r.our_max) { const o = el('div', 'ours'); o.style.left = pct(r.our_min); o.style.width = `calc(${pct(r.our_max)} - ${pct(r.our_min)})`; range.appendChild(o); }
    const m = el('div', 'med'); m.style.left = pct(r.median); range.appendChild(m);
    card.appendChild(range);
    card.appendChild(el('div', 'note', 'Синяя полоса: от 25 до 75 перцентиля; чёрная черта: медиана' + (r.our_min ? '; зелёная рамка: вилка банка' : '')));
  } else {
    card.appendChild(el('p', '', 'Вакансий с зарплатой меньше ' + DATA.min_sample + ' - медиана не считается, чтобы не вводить в заблуждение.'));
  }
  const p = el('p'); p.textContent = 'Вакансий с зарплатой: ' + r.count + (r.by_source ? ' · ' + r.by_source : ''); card.appendChild(p);
  if (r.funnel && r.funnel.length) {
    const f = el('ul', 'funnel');
    for (const line of r.funnel) { const li = el('li'); li.innerHTML = line; f.appendChild(li); }
    const d = el('details'); const sm = el('summary', '', 'Почему столько вакансий: что найдено и что отсеяно');
    d.appendChild(sm); d.appendChild(f); card.appendChild(d);
  }
  if (r.our_min || r.our_max) {
    const q = el('p'); q.appendChild(document.createTextNode('Вилка банка: ' + fmt(r.our_min) + ' – ' + fmt(r.our_max) + ' '));
    const cls = {'ниже рынка': 'st-low', 'в вилке': 'st-ok', 'выше рынка': 'st-high'}[r.status] || 'st-none';
    q.appendChild(el('span', 'status ' + cls, r.status));
    if (r.deviation !== null && r.deviation !== undefined) q.appendChild(document.createTextNode(' отклонение от медианы: ' + (r.deviation > 0 ? '+' : '') + (r.deviation * 100).toFixed(1) + '%'));
    card.appendChild(q);
  }
  out.appendChild(card);
  const list = DATA.vacancies[r.position + '|' + r.location] || [];
  if (list.length) {
    out.appendChild(el('h3', '', 'Вакансии: ' + list.length + (r.count > list.length ? ' с самой высокой зарплатой из ' + r.count + ' (все - в Excel)' : '')));
    const wrap = el('div', 'table-wrap'), t = el('table'), head = el('tr');
    for (const h of ['Вакансия', 'Зарплата', 'Работодатель', 'Регион', 'Сайт', 'Ссылка']) head.appendChild(el('th', '', h));
    t.appendChild(head);
    for (const v of list) {
      const tr = el('tr');
      tr.appendChild(el('td', '', v.title)); tr.appendChild(el('td', 'num', fmt(v.salary)));
      tr.appendChild(el('td', '', v.employer)); tr.appendChild(el('td', '', v.region)); tr.appendChild(el('td', '', v.source));
      const td = el('td');
      if (/^https:\/\//.test(v.url)) { const a = el('a', '', 'открыть'); a.href = v.url; a.target = '_blank'; a.rel = 'noopener'; td.appendChild(a); }
      tr.appendChild(td); t.appendChild(tr);
    }
    wrap.appendChild(t); out.appendChild(wrap);
  }
}
// ---------- Все найденные вакансии по сферам ----------
const vlist = document.getElementById('vlist');
let cur = null, page = 0;
const PAGE = 100;
function loadSphere(i) {
  if (window.VAC && window.VAC[i]) { showSphere(i); return; }
  vlist.textContent = 'Загрузка...';
  const sc = document.createElement('script');
  sc.src = DATA.data_folder + '/s' + i + '.js';
  sc.onload = () => showSphere(i);
  sc.onerror = () => { vlist.textContent = 'Не удалось загрузить список вакансий: папка «' + DATA.data_folder + '» должна лежать рядом со страницей.'; };
  document.body.appendChild(sc);
}
function opt(sel, value, text) { const o = el('option', '', text); o.value = value; sel.appendChild(o); }
function showSphere(i) {
  const d = window.VAC[i], L = d.lookups;
  cur = {d, L}; page = 0;
  vlist.innerHTML = '';
  const bar = el('div', 'vfilters');
  const fp = el('select'), fl = el('select'), fs = el('select'), q = el('input');
  q.placeholder = 'Поиск по названию или работодателю';
  opt(fp, '', 'Все должности'); opt(fl, '', 'Все города'); opt(fs, '', 'Все статусы');
  const used = (k) => [...new Set(d.rows.map(r => r[k]))];
  used(1).sort((a, b) => L.pos[a].localeCompare(L.pos[b], 'ru')).forEach(v => opt(fp, v, L.pos[v]));
  used(2).sort((a, b) => L.loc[a].localeCompare(L.loc[b], 'ru')).forEach(v => opt(fl, v, L.loc[v]));
  opt(fs, 'ok', '✓ в расчёте'); opt(fs, 'no', '✗ все отсеянные');
  used(5).forEach(v => { if (L.st[v] !== 'в расчёте') opt(fs, v, '✗ ' + L.st[v]); });
  [fp, fl, fs, q].forEach(x => { bar.appendChild(x); x.addEventListener(x === q ? 'input' : 'change', () => { page = 0; render(); }); });
  vlist.appendChild(bar);
  const info = el('div', 'muted'); vlist.appendChild(info);
  const wrap = el('div', 'table-wrap'); vlist.appendChild(wrap);
  const pager = el('div', 'pager'); vlist.appendChild(pager);
  cur.ui = {fp, fl, fs, q, info, wrap, pager};
  render();
}
function render() {
  const {d, L, ui} = cur;
  const okIdx = L.st.indexOf('в расчёте'), text = ui.q.value.trim().toLowerCase();
  const rows = d.rows.filter(r =>
    (ui.fp.value === '' || r[1] == ui.fp.value) && (ui.fl.value === '' || r[2] == ui.fl.value) &&
    (ui.fs.value === '' || (ui.fs.value === 'ok' ? r[5] === okIdx : ui.fs.value === 'no' ? r[5] !== okIdx : r[5] == ui.fs.value)) &&
    (!text || (r[0] + ' ' + r[7]).toLowerCase().includes(text)));
  const ok = rows.filter(r => r[5] === okIdx).length;
  ui.info.textContent = 'Найдено: ' + rows.length.toLocaleString('ru-RU') + ' · в расчёте: ' + ok.toLocaleString('ru-RU') + ' · отсеяно: ' + (rows.length - ok).toLocaleString('ru-RU');
  const pages = Math.max(1, Math.ceil(rows.length / PAGE)); page = Math.min(page, pages - 1);
  const t = el('table'), head = el('tr');
  for (const h of ['Вакансия', 'Должность', 'Город', 'Зарплата', 'Работодатель', 'Сайт', 'Статус', 'Ссылка']) head.appendChild(el('th', '', h));
  t.appendChild(head);
  for (const r of rows.slice(page * PAGE, page * PAGE + PAGE)) {
    const tr = el('tr');
    tr.appendChild(el('td', '', r[0])); tr.appendChild(el('td', '', L.pos[r[1]])); tr.appendChild(el('td', '', L.loc[r[2]]));
    tr.appendChild(el('td', 'num', r[3] ? fmt(r[3]) : '—')); tr.appendChild(el('td', '', r[7])); tr.appendChild(el('td', '', L.src[r[4]]));
    tr.appendChild(r[5] === okIdx ? el('td', 'ok', '✓ в расчёте') : el('td', 'no', '✗ ' + L.st[r[5]]));
    const td = el('td');
    if (/^https:\/\//.test(r[6])) { const a = el('a', '', 'открыть'); a.href = r[6]; a.target = '_blank'; a.rel = 'noopener'; td.appendChild(a); }
    tr.appendChild(td); t.appendChild(tr);
  }
  ui.wrap.innerHTML = ''; ui.wrap.appendChild(t);
  ui.pager.innerHTML = '';
  const prev = el('button', '', '← назад'), next = el('button', '', 'дальше →');
  prev.disabled = page === 0; next.disabled = page >= pages - 1;
  prev.onclick = () => { page--; render(); }; next.onclick = () => { page++; render(); };
  ui.pager.appendChild(prev); ui.pager.appendChild(el('span', 'muted', 'страница ' + (page + 1) + ' из ' + pages)); ui.pager.appendChild(next);
}
document.querySelectorAll('#spheres button').forEach(function (btn) {
  btn.addEventListener('click', function () {
    document.querySelectorAll('#spheres button').forEach(b => b.classList.remove('on'));
    btn.classList.add('on'); loadSphere(btn.dataset.file);
  });
});

pos.addEventListener('change', fillLocations);
document.getElementById('go').addEventListener('click', show);
fillLocations();

document.querySelectorAll('table.sortable').forEach(function (table) {
  table.querySelectorAll('th').forEach(function (th, idx) {
    th.addEventListener('click', function () {
      const body = table.tBodies[0], rows = Array.from(body.rows), asc = th.dataset.dir !== 'asc';
      table.querySelectorAll('th').forEach(h => delete h.dataset.dir); th.dataset.dir = asc ? 'asc' : 'desc';
      rows.sort(function (a, b) {
        let x = a.cells[idx].dataset.v, y = b.cells[idx].dataset.v;
        if (x === undefined) { x = a.cells[idx].innerText; y = b.cells[idx].innerText; }
        const nx = parseFloat(x), ny = parseFloat(y);
        const r = (!isNaN(nx) && !isNaN(ny)) ? nx - ny : String(x).localeCompare(String(y), 'ru');
        return asc ? r : -r;
      });
      rows.forEach(r => body.appendChild(r));
    });
  });
});
document.querySelectorAll('.filters:not(#spheres) button').forEach(function (btn) {
  btn.addEventListener('click', function () {
    document.querySelectorAll('.filters:not(#spheres) button').forEach(b => b.classList.remove('on'));
    btn.classList.add('on');
    const s = btn.dataset.sphere;
    document.querySelectorAll('[data-sphere-row]').forEach(e => { e.style.display = (!s || e.dataset.sphereRow === s) ? '' : 'none'; });
  });
});
"""


IN_CALC = "в расчёте"


def funnel_lines(funnel):
    """Разбор строки отчёта: найдено -> отсеяно по причинам -> в расчёте."""
    total = sum(funnel.values())
    lines = [f"<b>Найдено: {_int(total)}</b>"]
    if funnel.get(IN_CALC):
        lines.append(f"<span class='ok'>✓ в расчёте: {_int(funnel[IN_CALC])}</span>")
    for reason, n in sorted(funnel.items(), key=lambda x: -x[1]):
        if reason != IN_CALC:
            lines.append(f"<span class='no'>✗ {esc(reason)}: {_int(n)}</span>")
    return lines


def funnel_badge(funnel):
    if not funnel:
        return ""
    return ('<span class="why" tabindex="0">i<span class="tip">' + "<br>".join(funnel_lines(funnel))
            + "</span></span>")


def write_vacancy_files(result, folder):
    """Все найденные вакансии по сферам - отдельные файлы, страница загружает их по требованию.
    Возвращает список сфер в порядке номеров файлов."""
    records = result.get("records", [])
    # вакансия из строки «Россия» показывается один раз, если она уже есть в строке города
    in_city = {(v["source"], v["external_id"], v["group"]) for v in records if v["target_location"] != "Россия"}
    seen, items = set(), []
    for v in records:
        key = (v["source"], v["external_id"], v["group"], v["target_location"])
        if key in seen:
            continue
        seen.add(key)
        if v["target_location"] == "Россия" and (v["source"], v["external_id"], v["group"]) in in_city:
            continue
        items.append(v)
    index = {name: {} for name in ("pos", "loc", "st", "src")}

    def idx(kind, value):
        table = index[kind]
        if value not in table:
            table[value] = len(table)
        return table[value]

    by_sphere = defaultdict(list)
    for v in items:
        sphere = SPHERE_OF.get(v["group"], "Другое")
        by_sphere[sphere].append([
            v["title"], idx("pos", v["group"]), idx("loc", v["target_location"]), round(v["salary_rub"] or 0),
            idx("src", SOURCE_NAMES.get(v["source"], v["source"])), idx("st", v["status"]),
            v["url"] if str(v.get("url", "")).startswith("http") else "", v["employer"],
        ])
    os.makedirs(folder, exist_ok=True)
    order = [sp for sp in SPHERES + ["Другое"] if sp in by_sphere]
    lookups = {kind: list(table) for kind, table in index.items()}
    for i, sphere in enumerate(order):
        rows = sorted(by_sphere[sphere], key=lambda r: (r[5] != index["st"].get(IN_CALC, -1), -r[3]))
        payload = json.dumps({"lookups": lookups, "rows": rows}, ensure_ascii=False).replace("</", "<\\/")
        with open(os.path.join(folder, f"s{i}.js"), "w", encoding="utf-8") as f:
            f.write(f"window.VAC=window.VAC||{{}};window.VAC[{i}]={payload};")
    return [(sphere, len(by_sphere[sphere])) for sphere in order]


def build(result, path, min_sample, public=False):
    """public=True - версия для открытого сайта: без вилок зарплат банка."""
    stats, used, raw = result["stats"], result["used"], result.get("raw", [])
    positions = list(dict.fromkeys(s["position"] for s in stats))
    unique_raw = {(v["source"], v["external_id"]) for v in raw}

    # Каждая вакансия один раз, даже если она входит в несколько строк (город и «Россия»)
    unique_used = {}
    for v in used:
        unique_used.setdefault((v["source"], v["external_id"], v["position"]), v)

    # По профессиям во всех городах
    by_pos = defaultdict(list)
    for v in unique_used.values():
        by_pos[v["position"]].append(v["salary_rub"])
    pos_median = {p: median(vals) for p, vals in by_pos.items() if len(vals) >= min_sample}
    medians = sorted(pos_median.values())
    top_pay = sorted(pos_median.items(), key=lambda x: -x[1])[:8]
    top_demand = sorted(((p, len(v)) for p, v in by_pos.items()), key=lambda x: -x[1])[:8]
    sources = Counter(SOURCE_NAMES.get(src, src) for src, _id in {(v["source"], v["external_id"]) for v in used})

    def lst(items, fmt):
        return "<ol class='list'>" + "".join(f"<li>{esc(p)} - {fmt(v)}</li>" for p, v in items) + "</ol>"

    # Сферы
    spheres = defaultdict(lambda: {"count": 0, "values": []})
    for v in unique_used.values():
        sp = spheres[SPHERE_OF.get(v["position"], "Другое")]
        sp["count"] += 1
        sp["values"].append(v["salary_rub"])
    max_cnt = max((s["count"] for s in spheres.values()), default=0)
    sph_med = {k: median(s["values"]) for k, s in spheres.items() if s["values"]}
    max_med = max(sph_med.values(), default=0)
    sphere_rows = "".join(
        f"<tr><td>{esc(k)}</td><td>{bar(s['count'], max_cnt, _int(s['count']))}</td>"
        f"<td>{bar(sph_med.get(k), max_med, money(sph_med.get(k)))}</td></tr>"
        for k, s in sorted(spheres.items(), key=lambda x: -x[1]["count"]))

    # Таблица всех позиций
    table_rows = []
    for s in stats:
        dev = s["deviation"]
        table_rows.append(
            f'<tr data-sphere-row="{esc(SPHERE_OF.get(s["position"], "Другое"))}">'
            f'<td>{esc(s["position"])}</td><td>{esc(s["location"])}</td>'
            f'<td class="num" data-v="{s["median"] or 0}">{money(s["median"])}</td>'
            f'<td class="num" data-v="{s["p25"] or 0}">{money(s["p25"])} – {money(s["p75"])}</td>'
            f'<td class="num" data-v="{s["count"]}">{s["count"]}{funnel_badge(s.get("funnel"))}</td>'
            f'<td>{esc(s["sources"])}</td>'
            + ("" if public else
               f'<td class="num" data-v="{s["our_min"] or 0}">{money(s["our_min"])} – {money(s["our_max"])}</td>'
               f'<td class="num" data-v="{dev if dev is not None else -999}">'
               f'{"" if dev is None else f"{dev * 100:+.1f}%"}</td>'
               f'<td>{esc(s["status"])}</td>')
            + '</tr>')
    filters = '<button class="on" data-sphere="">Все</button>' + "".join(
        f'<button data-sphere="{esc(k)}">{esc(k)}</button>' for k in SPHERES + ["Другое"]
        if any(SPHERE_OF.get(p, "Другое") == k for p in positions))

    # Данные для «Подбора»
    vac = defaultdict(list)
    for v in sorted(used, key=lambda v: -(v["salary_rub"] or 0)):
        key = f'{v["position"]}|{v["target_location"]}'
        if len(vac[key]) < 40:  # на странице - до 40 вакансий с самой высокой зарплатой, все - в Excel
            vac[key].append({"title": v["title"], "salary": v["salary_rub"], "employer": v["employer"],
                             "region": v["region"], "source": SOURCE_NAMES.get(v["source"], v["source"]),
                             "url": v["url"] or ""})
    data = {
        "min_sample": min_sample,
        "rows": [{**{k: s[k] for k in ("position", "location", "median", "p25", "p75", "count", "by_source")
                     + (() if public else ("our_min", "our_max", "deviation", "status"))},
                  "funnel": funnel_lines(s.get("funnel") or {})} for s in stats],
        "vacancies": vac,
    }
    data_folder = os.path.splitext(os.path.basename(path))[0] + "_data"
    sphere_files = write_vacancy_files(result, os.path.join(os.path.dirname(path) or ".", data_folder))
    data["data_folder"] = data_folder
    data_json = json.dumps(data, ensure_ascii=False, default=str).replace("</", "<\\/")
    sphere_buttons = "".join(f'<button data-file="{i}">{esc(sp)} ({_int(n)})</button>'
                             for i, (sp, n) in enumerate(sphere_files))
    options = "".join(f'<option value="{esc(p)}">{esc(p)}</option>' for p in positions)
    statuses = Counter(s["status"] for s in stats)

    page = f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Мониторинг зарплат</title><style>{CSS}</style></head>
<body><div class="wrap">
<h1>Мониторинг уровня заработных плат</h1>
<div class="muted">Дата актуальности: {result['date']:%d.%m.%Y} · источники: {esc(', '.join(result.get('sources', [])))}</div>
<div class="kpis">
<div class="kpi"><span class="muted">Должностей</span><b>{len(positions)}</b></div>
<div class="kpi"><span class="muted">Городов</span><b>{len({s['location'] for s in stats})}</b></div>
<div class="kpi"><span class="muted">Уникальных вакансий</span><b>{_int(len(unique_raw))}</b><span class="muted small">по всем запросам: {_int(len(raw))}</span></div>
<div class="kpi"><span class="muted">В расчёте</span><b>{_int(len({(v["source"], v["external_id"]) for v in used}))}</b></div>
<div class="kpi"><span class="muted">Медиана по должностям</span><b>{money(medians[len(medians) // 2] if medians else None)}</b></div>
{"" if public else f"<div class='kpi'><span class='muted'>Ниже рынка / в вилке / выше</span><b>{statuses.get('ниже рынка', 0)} / {statuses.get('в вилке', 0)} / {statuses.get('выше рынка', 0)}</b></div>"}
</div>

<h2>Подбор по профессии</h2>
<div class="card"><div class="picker">
<label>Профессия<select id="pos">{options}</select></label>
<label>Город<select id="loc"></select></label>
<button class="go" id="go">Показать</button>
</div><div class="result" id="result"></div></div>

<h2>Рейтинги</h2>
<div class="cards">
<div class="card"><h3>💰 Самые высокие зарплаты</h3>{lst(top_pay, money)}</div>
<div class="card"><h3>📈 Больше всего вакансий</h3>{lst(top_demand, lambda n: _int(n) + ' вакансий')}</div>
<div class="card"><h3>🌐 Вакансий по сайтам</h3>{lst(sources.most_common(), lambda n: _int(n) + ' в расчёте')}</div>
</div>

<h2>Сферы</h2>
<div class="table-wrap"><table><tr><th>Сфера</th><th>Вакансий в расчёте</th><th>Медиана зарплаты</th></tr>{sphere_rows}</table></div>

<h2>Все позиции</h2>
<div class="filters">{filters}</div>
<div class="table-wrap"><table class="sortable"><thead><tr><th>Должность</th><th>Город</th><th>Медиана</th>
<th>25–75 перцентили</th><th>Вакансий</th><th>Источники</th>{"" if public else "<th>Вилка банка</th><th>Отклонение</th><th>Статус</th>"}</tr></thead>
<tbody>{''.join(table_rows)}</tbody></table></div>
<p class="note">Нажмите на заголовок столбца, чтобы отсортировать. Наведите на значок «i» рядом с числом вакансий,
чтобы увидеть, сколько вакансий найдено и почему часть не вошла в расчёт. Медиана считается, если зарплата указана
хотя бы в {min_sample} вакансиях.</p>

<h2>Все найденные вакансии</h2>
<p class="muted">Выберите сферу: появятся все найденные вакансии с пометкой ✓ «в расчёте» или ✗ с причиной отсева
и ссылкой на сайт-источник.</p>
<div class="filters" id="spheres">{sphere_buttons}</div>
<div id="vlist"></div>
</div>
<script type="application/json" id="data">{data_json}</script>
<script>{JS}</script></body></html>"""
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)
    return path
