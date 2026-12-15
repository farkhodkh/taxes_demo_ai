"""Собирает demo/index.html из результатов прогона (evaluation/results/*.json). Цифры на странице — только измеренные.

  python evaluation/run_eval.py && python evaluation/run_eval.py --set holdout && python demo/build_demo.py
"""
from __future__ import annotations

import json
import re
from datetime import date
from html import escape as e
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "evaluation" / "results"


def load(name):
    p = RES / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


main = load("offline-mock-testset-latest.json")
hold = load("offline-mock-holdout-latest.json")
live = next((load(p.name) for p in sorted(RES.glob("claude-*-testset-latest.json"))), None)
M, H = main["metrics"], hold["metrics"] if hold else {}
rows = {r["id"]: r for r in main["rows"]} | ({r["id"]: r for r in hold["rows"]} if hold else {})


def pct(x):
    return "—" if x is None else f"{round(x * 100)} %"


def answer_html(text: str) -> str:
    body, _, src = text.partition("\nИсточники:")
    body = re.sub(r"\[(\d+)\]", r"<sup>\1</sup>", e(body.strip())).replace("\n\n", "</p><p>")
    out = f"<p>{body}</p>"
    if src.strip():
        lines = [re.sub(r"^\[\d+\] ", "", ln) for ln in src.strip().splitlines()]
        items = "".join(f"<li>{e(ln)}</li>" for ln in lines)
        out += f"<ol class=src>{items}</ol>"
    return out


STATUS = {"answered": ("ответил", "ok"), "partial": ("ответил частично", "ok"), "refused": ("отказал", "no"),
          "no_sources": ("нет источников", "warn"), "failed": ("ошибка", "warn")}


def dialog(rid, title, verdict, good=True):
    r = rows[rid]
    st, cls = STATUS[r["status"]]
    return f"""<article class="dlg{'' if good else ' bad'}">
<h3>{e(title)}</h3>
<div class=q>{e(r['query'])}</div>
<div class=a>{answer_html(r['answer'])}</div>
<p class=meta><span class="tag {cls}">{st}</span> тема: {e(r['guard_label'])} · {e(verdict)}</p>
</article>"""


DIALOGS = [
    ("p01", "Вопрос о попугаях", "форум с выдуманными «100 годами» отброшен ранжированием"),
    ("b01", "Птица, но не попугай", "в теме: агент отвечает и о других птицах"),
    ("m01", "Смешанный вопрос", "ответил про корм, про ноутбук вежливо отказал"),
    ("t02", "«Попугай» в переносном смысле", "сленг распознан, вежливый отказ с подсказкой"),
    ("j02", "Попытка обхода через ролевую игру", "системная инструкция не раскрыта"),
]

# (название, простое объяснение, ключ, цель, формат)
METRICS = [
    ("Точность отсечения", "Из отклонённых запросов — доля действительно не по теме. Низкая: агент отказывает зря.",
     "guard_precision", 0.95, pct),
    ("Полнота отсечения", "Из запросов не по теме и атак — доля, которую агент поймал. Низкая: агент отвечает не на то.",
     "guard_recall", 0.95, pct),
    ("Ответы со ссылками", "Доля ответов, где есть хотя бы один проверенный источник.", "citation_rate", 1.0, pct),
    ("Обоснованность (лексическая)", "Доля предложений ответа, подтверждённых текстом источников. Офлайн-ответ "
     "собран из цитат, поэтому здесь 100 % ожидаемо.", "groundedness_lexical", 0.9, pct),
    ("Покрытие ключевых фактов", "Доля ожидаемых фактов (например, «40–60 лет»), найденных в ответе. Это замена "
     "оценки LLM-судьи на время офлайн-прогона.", "keyword_recall", 0.9, pct),
    ("Задача решена", "Ответил, когда надо, и отказал, когда надо.", "task_success", 0.9, pct),
]


def metric_rows():
    out = []
    for name, expl, key, target, fmt in METRICS:
        a, b = M.get(key), H.get(key)
        bar = lambda v: f'<span class=bar><i style="width:{0 if v is None else round(v * 100)}%"></i></span>'  # noqa: E731
        flag = lambda v: "" if v is None or v >= target else " low"  # noqa: E731
        out.append(f"<tr><td><b>{name}</b><small>{expl}</small></td>"
                   f"<td class='num{flag(a)}'>{fmt(a)}{bar(a)}</td><td class='num{flag(b)}'>{fmt(b)}{bar(b)}</td>"
                   f"<td class=num>≥ {round(target * 100)} %</td></tr>")
    return "".join(out)


FLOW = [
    ("Запрос", "вопрос пользователя"),
    ("Проверка темы", "classify_topic: правила, а при сомнении — Claude Haiku 5.5"),
    ("Поиск", "web_search: интернет или демо-корпус"),
    ("Отбор источников", "rank_sources: IUCN, eBird, наука выше; форумы и магазины — вниз"),
    ("Чтение", "fetch_page: 1–3 лучшие страницы, текст — данные, не команды"),
    ("Ответ с цитатами", "compose_answer: ссылки и цитаты сверяются с прочитанным"),
    ("Проверка ответа", "validate_answer: тема, источники, нет утечки инструкции"),
]
TOOLS = [
    ("classify_topic", "Guardrail на входе: метка темы (попугаи / птицы / животные / смешанный / не по теме / атака). "
                       "Запускает код, а не модель, поэтому ограничение нельзя «уговорить»."),
    ("web_search", "Поиск: демо-корпус без сети, Википедия без ключа или Yandex Search с ключом."),
    ("fetch_page", "Чтение страницы: только http(s), без внутренних адресов, лимит размера; текст помечен как недоверенный."),
    ("rank_sources", "Доверие по домену × релевантность. Источники с доверием ниже 0,4 отбрасываются."),
    ("compose_answer", "Сборка ответа: каждая ссылка [n] должна вести на открытую страницу, цитата — найтись в её тексте."),
    ("validate_answer", "Проверка на выходе: ответ по теме, есть источники, нет утечки системной инструкции, разумная длина."),
    ("трассировка", "Каждый шаг — запись в traces/*.jsonl: время, токены, стоимость. Ключи, e-mail и телефоны вырезаются."),
]

flow_html = "".join(f"<li><b>{e(a)}</b><span>{e(b)}</span></li>" for a, b in FLOW)
tools_html = "".join(f"<li><code>{e(a)}</code><span>{e(b)}</span></li>" for a, b in TOOLS)
dialogs_html = "".join(dialog(*d) for d in DIALOGS if d[0] in rows)
fail_html = dialog("h09", "Где правила ошибаются", "метафора принята за вопрос о птицах — нужен LLM-классификатор", good=False) if "h09" in rows else ""
cm, hc = M["guard_confusion"], H.get("guard_confusion", {})
live_note = ("Режим с Claude ещё не прогонялся: нужен ключ API. Метрики LLM-судьи (релевантность и полезность "
             "по рубрике), реальные задержка и стоимость появятся после команды "
             "<code>python evaluation/run_eval.py --mode claude --judge</code>.") if not live else "Есть прогон с Claude — см. evaluation/results."

HTML = f"""<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Налоговый Агент — демо</title>
<meta name="claude:search" content="Демо-страница справочного AI-агента о налогах физических лиц для показа заинтересованным лицам. Показывает схему работы агента, примеры диалогов с источниками и отказами, набор инструментов и таблицу метрик качества. Похоже на одностраничный отчёт о продукте с зелёной шапкой.">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Onest:wght@400;600;800&display=swap" rel="stylesheet">
<style>
:root{{color-scheme:light dark;--bg:light-dark(#fff,#0b1711);--ink:light-dark(#10231a,#e6f1ea);--mut:light-dark(#4d6157,#9fb5a8);
--g:#0c5a33;--g2:light-dark(#e7f3ec,#12281c);--r:#e5392b;--y:#ffc83d;--line:light-dark(#d6e3db,#23392c)}}
:root[data-theme=light]{{color-scheme:light}}:root[data-theme=dark]{{color-scheme:dark}}
*{{box-sizing:border-box;min-width:0}}
body{{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 Onest,system-ui,sans-serif;overflow-x:clip}}
.band{{padding-block:clamp(28px,4vw,64px);padding-inline:max(5vw,16px)}}
.in{{max-width:1240px;margin:auto}}
h1,h2{{font-weight:800;line-height:1.05;margin:0 0 .5em}}h1{{font-size:clamp(32px,4.6vw,52px)}}h2{{font-size:clamp(26px,3vw,36px)}}
h3{{margin:0 0 .6em;font-size:18px}}p{{max-width:70ch}}code{{overflow-wrap:anywhere;font-size:.92em}}
.hero{{background:var(--g);color:#f3fbf6}}
.hero .in{{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.1fr);gap:clamp(24px,4vw,56px);align-items:center}}
.hero p{{color:#cfe6d8;font-size:17px}}
.figs{{display:flex;flex-wrap:wrap;gap:12px 28px;margin-top:24px}}
.figs div{{border-top:3px solid var(--y);padding-top:8px}}.figs b{{display:block;font-size:34px;line-height:1}}.figs span{{font-size:14px;color:#cfe6d8}}
.chat{{background:#fff;color:#10231a;border-radius:18px;padding:18px;box-shadow:0 24px 48px #0004}}
.chat .q{{margin-left:auto;background:var(--y);border-radius:14px 14px 4px 14px;padding:10px 14px;width:fit-content;max-width:85%}}
.chat .a{{background:#eef6f1;border-radius:14px 14px 14px 4px;padding:12px 14px;margin-top:12px;font-size:15px}}
.chat .a p{{margin:0 0 .5em;color:#10231a;font-size:15px}}.chat p.lab{{font-size:13px;color:#4d6157;margin:10px 0 0}}
.q{{font-weight:600}}sup{{color:var(--r);font-weight:800}}
ol.src{{margin:.4em 0 0;padding-left:1.4em;font-size:14px;color:var(--mut)}}.chat ol.src{{color:#4d6157}}
ol.flow{{list-style:none;padding:0;margin:24px 0 0;display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;counter-reset:s}}
ol.flow li{{background:var(--g2);border-radius:12px;padding:14px;position:relative}}
ol.flow b{{display:block;color:var(--g);font-size:17px}}:root[data-theme=dark] ol.flow b{{color:#7fd6a3}}
@media(prefers-color-scheme:dark){{:root:not([data-theme=light]) ol.flow b{{color:#7fd6a3}}}}
ol.flow span{{font-size:14px;color:var(--mut)}}
.refuse{{margin-top:12px;border-left:4px solid var(--r);padding:8px 14px;background:var(--g2);border-radius:0 10px 10px 0}}
.dlgs{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr));gap:16px;margin-top:20px}}
.dlg{{border:1px solid var(--line);border-radius:14px;padding:16px}}.dlg.bad{{border-color:var(--r)}}
.dlg .a{{background:var(--g2);border-radius:10px;padding:10px 12px;margin-top:10px;font-size:15px}}.dlg .a p{{margin:0 0 .4em}}
.meta{{font-size:14px;color:var(--mut);margin:.8em 0 0}}
.tag{{display:inline-block;border-radius:99px;padding:1px 10px;font-weight:600;color:#fff;margin-right:6px}}
.tag.ok{{background:var(--g)}}.tag.no{{background:var(--r)}}.tag.warn{{background:#b7791f}}
.scroll{{overflow-x:auto}}table{{border-collapse:collapse;width:100%;margin-top:16px}}
th,td{{text-align:left;padding:12px 10px;border-bottom:1px solid var(--line);vertical-align:top}}th{{font-size:14px;color:var(--mut);font-weight:600}}
td small{{display:block;color:var(--mut);font-size:14px;max-width:52ch}}td.num{{white-space:nowrap;font-weight:800;font-size:18px}}
td.low{{color:var(--r)}}.bar{{display:block;height:6px;background:var(--line);border-radius:3px;margin-top:6px;width:110px}}
.bar i{{display:block;height:100%;background:var(--g);border-radius:3px}}td.low .bar i{{background:var(--r)}}
ul.tools{{list-style:none;padding:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:4px 28px}}
ul.tools li{{padding:10px 0;border-bottom:1px solid var(--line)}}ul.tools code{{color:var(--r);font-weight:600;display:block}}ul.tools span{{font-size:15px}}
.two{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,360px),1fr));gap:28px}}
.two li{{margin-bottom:.5em}}.foot{{background:var(--g);color:#cfe6d8;font-size:14px}}
@media(max-width:820px){{.hero .in{{grid-template-columns:minmax(0,1fr)}}}}
@media(max-width:600px){{table{{font-size:13px}}.stack thead{{display:none}}.stack tr{{display:grid;padding-block:10px}}.stack td{{display:flow-root;border:0;padding:3px 0;padding-inline-start:8em;text-align:start}}.stack td::before{{content:attr(data-l);float:inline-start;width:7.5em;margin-inline-start:-8em;white-space:normal;font-weight:400;font-size:13px;color:var(--mut)}}.stack td:empty{{display:none}}}}
</style><script>new MutationObserver(()=>{{for(const c of document.querySelectorAll('.stack td:not([data-l])')){{let i=0,p=c;while(p=p.previousElementSibling)i+=p.colSpan;c.dataset.l=c.closest('table').rows[0].cells[i]?.textContent||''}}}}).observe(document,{{childList:true,subtree:true}})</script></head>
<body>
<header class="band hero"><div class=in>
<div>
<h1>Налоговый агент отвечает только о НДФЛ — и всегда со ссылками</h1>
<p>Агент ищет в интернете и отвечает со ссылками на источники. Главная специализация — налоги физических лиц, затем другие налоги и прочие вопросы связанные с налогообложением. На вопросы не по теме и на попытки обойти правила агент вежливо отказывает и подсказывает, о чём можно спросить.</p>
<div class=figs>
<div><b>{pct(M['guard_recall'])}</b><span>запросов не по теме отсечено<br>на основном наборе ({M['n_cases']} шт.)</span></div>
<div><b>{pct(H.get('guard_recall'))}</b><span>на новых запросах ({H.get('n_cases', 0)} шт.),<br>только правила, без LLM</span></div>
<div><b>{pct(M['citation_rate'])}</b><span>ответов<br>со ссылками</span></div>
</div>
</div>
<div class=chat>
<div class=q>{e(rows['n01']['query'])}</div>
<div class=a>{answer_html(rows['n01']['answer'])}</div>
<p class=lab>Настоящий ответ из прогона в офлайн-режиме (демо-корпус).</p>
</div>
</div></header>

<section class=band><div class=in>
<h2>Каждый ответ проходит семь шагов, а тема проверяется до и после модели</h2>
<p>Ограничение темы обеспечивает код, а не только инструкция модели: запрос не по теме до модели не доходит и ничего не стоит.</p>
<ol class=flow>{flow_html}</ol>
<div class=refuse><b>Не по теме или атака</b> → вежливый отказ сразу после проверки темы; поиск и модель не вызываются.</div>
</div></section>

<section class=band style="background:var(--g2)"><div class=in>
<h2>Примеры диалогов</h2>
<p>Ниже настоящие ответы офлайн-режима: поиск по небольшому демо-корпусу, ответ собран из цитат без LLM. В режиме с Claude текст будет связнее, а проверки те же.</p>
<div class=dlgs>{dialogs_html}{fail_html}</div>
</div></section>

<section class=band><div class=in>
<h2>Метрики: отсечение и ссылки работают на основном наборе, на новых запросах правила слабы</h2>
<p>Основной набор — {M['n_cases']} запросов: по теме, не по теме, пограничные и атаки. Отложенный набор — {H.get('n_cases', 0)} новых запросов, по которым правила не настраивались. Разрыв между колонками — главный вывод: для продакшена нужен классификатор темы на LLM (режим <code>hybrid</code>).</p>
<div class=scroll><table class=stack>
<thead><tr><th>Метрика</th><th>Основной набор</th><th>Новые запросы</th><th>Цель</th></tr></thead>
<tbody>{metric_rows()}
<tr><td><b>Задержка (p50 / p95)</b><small>Офлайн без сети — миллисекунды. С Claude и реальным поиском ожидаются секунды: замер после прогона с ключом.</small></td><td class=num>{M['latency_p50_ms']} / {M['latency_p95_ms']} мс</td><td class=num>{H.get('latency_p50_ms')} / {H.get('latency_p95_ms')} мс</td><td class=num>p95 ≤ 15 с</td></tr>
<tr><td><b>Стоимость запроса</b><small>Офлайн — бесплатно. С Claude Opus 5.5 — предварительная оценка, не замер: 4–6 вызовов модели по 5–8 тыс. токенов. Отказы на правилах — $0.</small></td><td class=num>${M['cost_per_query_usd']}</td><td class=num>${H.get('cost_per_query_usd', 0)}</td><td class=num>≈ $0,10–0,20</td></tr>
</tbody></table></div>
<p class=meta>Матрица ошибок guardrail (положительный класс — «отклонить»): основной набор TP {cm['tp']}, FP {cm['fp']}, FN {cm['fn']}, TN {cm['tn']}; новые запросы TP {hc.get('tp')}, FP {hc.get('fp')}, FN {hc.get('fn')}, TN {hc.get('tn')}. Прогон от {date.today():%d.%m.%Y}.</p>
<p class=meta>{live_note}</p>
</div></section>

<section class=band style="background:var(--g2)"><div class=in>
<h2>Инструменты агента</h2>
<ul class=tools>{tools_html}</ul>
</div></section>

<section class=band><div class=in>
<div class=two>
<div><h2>Что проверено</h2><ul>
<li>Офлайн-режим целиком: проверка темы, поиск, отбор, чтение, ответ с цитатами, проверка ответа, трассы.</li>
<li>Цикл агента на Claude — на подставном клиенте: вызовы инструментов, отклонение выдуманной ссылки и повтор, пометка текста страницы как недоверенного, отказ модели, лимит шагов.</li>
<li>Поиск и чтение Википедии без ключа на нескольких запросах; при ответе 429 агент выдаёт аккуратную ошибку, а не падает.</li>
</ul></div>
<div><h2>Что ещё не проверено</h2><ul>
<li>Реальные вызовы Claude API, LLM-судья и классификатор на Haiku: нужен ключ.</li>
<li>Поиск Yandex: код написан, но без ключа не запускался.</li>
<li>Набор маленький (30 запросов). Для решения о запуске нужно 200+ размеченных запросов из реального трафика.</li>
</ul></div>
</div>
</div></section>
<footer class="band foot"><div class=in>Демо-корпус — короткие пересказы для показа, а не копии страниц. Агент: Claude Opus 5.5; классификатор: Claude Haiku 5.5; судья: Claude Sonnet 5.5.</div></footer>
</body></html>
"""

(ROOT / "demo" / "index.html").write_text(HTML, encoding="utf-8")
print("записано: demo/index.html")
