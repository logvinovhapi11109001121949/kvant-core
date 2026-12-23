## Активация workflow K0 (один ручной шаг)

Токен конвейера не имеет права писать в `.github/workflows/`, поэтому:

1. Открой в браузере: `logvinovhapi11109001121949/kvant-core` → **Add file → Create new file**.
2. В поле имени введи `.github/workflows/k0_spike.yml` (путь создастся сам).
3. Вставь содержимое целиком из `tools/k0_spike_workflow.yml`.
4. Commit: `W-335a: activate K0 workflow`.

После этого workflow появится во вкладке **Actions** как «K0 DSU-spike» с кнопкой **Run workflow**:
вставляешь ссылку на базовый GSI (+ md5 при желании) — через ~15 минут готов артефакт `kvant-gsi-w335-spike`.

## Базовый GSI

Передаётся временной ссылкой с Яндекс Диска через dispatch input; обязательная сверка md5;
истёкшая/битая ссылка → workflow падает (fail-closed), не качает мусор. Готовый образ — в Actions Artifacts.
