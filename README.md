# mysql-codestyle

Офлайн-линтер кодстайла хранимых процедур MySQL. Работает в браузере: SQLFluff запускается прямо на странице
через Pyodide (WebAssembly), SQL никуда не отправляется.

## Скачать

[mysql-codestyle.exe](https://github.com/yepppoison/mysql-codestyle/releases/latest) — один файл для Windows.
Двойной щелчок запускает локальный сервер и открывает страницу в браузере. Выход — закрыть окно консоли.
EXE без подписи Authenticode, контрольная сумма — в `SHA256SUMS.txt` на странице релиза.

## Как пользоваться

1. Откройте `.sql` файл кнопкой «Открыть файл», перетащите его в редактор или вставьте текст.
2. Выберите режим: **Целый файл** — процедура целиком (DELIMITER, CREATE PROCEDURE ...);
   **Фрагмент** — кусок кода из середины процедуры.
3. Проверка запускается сама после вставки, открытия файла или паузы в наборе (Ctrl+Enter — проверить сразу).
4. Нарушения подчёркнуты в редакторе, справа — список: **«Исправить вручную»** и **«Исправятся автоматически»**.
   Клик по нарушению переходит к строке. Фильтр и «Скопировать отчёт» — над списком.
5. Справа от исходника — исправленный вариант. «Применить все исправления» переносит его в редактор.
   Для файлов от 1 000 строк исправления готовятся по кнопке **«Подготовить исправления»**.
   Автоисправление меняет только оформление, регистр и необязательный `AS`. Переименование локальных
   переменных и курсоров включается отдельной галочкой.
6. Исправленный вариант можно скопировать или скачать как `имя.fixed.sql`. Окончания строк CRLF/LF сохраняются.

Долгую проверку можно прервать кнопкой «Остановить». Список правил — в [docs/RULES.md](docs/RULES.md).

## Сборка

Нужны Python 3.10+ и Node.js 22.12+.

```bat
python -m venv .venv
.venv\Scripts\python -m pip install sqlfluff==4.5.0 "setuptools>=69" wheel -e plugin
.venv\Scripts\python scripts\build_bundle.py
cd web
npm ci
npm run build
cd ..
run-local.cmd
```

Страница откроется на http://127.0.0.1:8080/ . `build-exe.cmd` упаковывает `web\dist` в
`release\mysql-codestyle.exe` (компилятор `csc.exe` из .NET Framework 4.x есть в Windows 10/11).

`scripts/build_bundle.py` кладёт в `web/public/` Pyodide, закреплённые wheel, собранный плагин и копию конфига.
Версии и sha256 закреплены в `scripts/bundle-lock.json`. Без интернета архив Pyodide и wheel можно передать
заранее: `--pyodide-archive PATH` и `--wheels-dir DIR`.

## Развёртывание на статическом хостинге

Выложить содержимое `web/dist/` как есть (пути относительные). Нужные заголовки:

| Что | Значение |
|---|---|
| MIME `.wasm` | `application/wasm` (обязательно) |
| MIME `.mjs`, `.js` | `text/javascript` |
| CSP | `default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; worker-src 'self'; connect-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; object-src 'none'; base-uri 'self'; form-action 'none'; frame-ancestors 'none'` |

## Как изменить правила

1. Изменить `config/.sqlfluff` (только ASCII) и/или правила в `plugin/src/sqlfluff_dbsp/rules/`.
   Новое правило добавить в `rules/__init__.py: ALL_RULES`, `rule_map.py` и `docs/RULES.md`.
2. При изменении плагина поднять версию в `plugin/src/sqlfluff_dbsp/__init__.py` и `plugin/pyproject.toml`.
3. `python scripts/build_bundle.py --rules-only`, затем `npm run build` в `web/` и `build-exe.cmd`.

## Структура

```
config/.sqlfluff                 конфиг SQLFluff (ASCII)
plugin/src/sqlfluff_dbsp/        плагин правил sqlfluff-dbsp
scripts/                         сборка бандла и EXE
web/                             страница: Vite + TypeScript + CodeMirror 6
launcher/                        однофайловый запускатор для EXE
docs/RULES.md                    пункты кодстайла и правила
```
