# Proposal

## Why

Интеграция объявляет поддержку Home Assistant 2026.10.0 (`hacs.json`), а тестовый стек ставит
2026.10.4: `pytest-homeassistant-custom-component==0.13.375`. Поддержка 2026.10.0 не проверялась — на
этой версии тесты не гоняются, а `openspec/config.yaml` и вовсе говорит «2026.11+». Три объявления
расходятся между собой, и пользователю обещана версия, на которой никто ничего не проверял.

Сквозное правило — `conventions/dependency-and-test-stack`: объявленный минимум равен версии, которую
ставит закреплённый тестовый стек, а расхождение обнаруживается автоматической проверкой.

## What Changes

- `hacs.json`: `homeassistant` 2026.10.0 → 2026.10.4 — версия, на которой идут тесты.
- `openspec/config.yaml`: «Home Assistant 2026.11+» → «2026.10.4+», с той же оговоркой, что и в
  правиле.
- `tests/test_stack.py`: сравнение минимума из `hacs.json` с установленной версией Home Assistant.
- `docs/live-check.md`: требование к версии Home Assistant уточняется до 2026.10.4.
- **BREAKING** для канала обновлений: пользователи на Home Assistant 2026.10.0–2026.10.3 перестают
  получать новые версии интеграции, пока не обновят Home Assistant; уже установленная версия
  продолжает работать. Влияние называется в заметках следующего релиза.

## Capabilities

### New Capabilities

Нет.

### Modified Capabilities

- `mtdx62-connection`: минимум Home Assistant берётся из правила `conventions/dependency-and-test-stack`,
  сценарии про установку приведены к проверенной версии 2026.10.4.

## Impact

- Меняются `hacs.json`, `openspec/config.yaml`, `tests/test_stack.py`, `docs/live-check.md`. Код
  интеграции не меняется: сущности, мастер настройки и зависимости те же.
- Применяются `conventions/dependency-and-test-stack` (минимум равен проверенной версии) и
  `conventions/single-source-values` (копии значения сверяются тестом).
- Библиотека `mtdx62-modbus-library==0.5.1` не меняется: её нижняя граница `modbus-connection>=4.12.3`
  остаётся ниже 4.12.4, которую ставит Home Assistant 2026.10.4.
- Quality scale: `dependency-transparency` (зависимость и её версия не менялись) и `test-coverage`
  (новый тест входит в общий прогон); правок в `quality_scale.yaml` нет.
