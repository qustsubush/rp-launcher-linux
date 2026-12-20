# RP Launcher Linux

Графическое приложение для установки, патчей и запуска **Majestic RP** и **RAGE Multiplayer** на Linux в префиксе Steam-версии Grand Theft Auto V (appid `271590`).

## Возможности

- В разделе «Главная» выбирается игра: **Rage MP** или **Majestic RP**.
- Один общий пропатченный Proton для обеих игр. По умолчанию используется `Proton - Experimental`, его патченная копия называется `Proton - Experimental (GTA RP)` и появляется в списке совместимости Steam.
- Установка в один клик: общие шаги (Proton, compat tool, `steam://` handler, DllOverrides, фикс русской раскладки) выполняются один раз и переиспользуются обеими играми.
- Majestic RP: PowerShell, лаунчер, эмодзи, «Россия Онлайн», рекомендуемый профиль производительности, GameMode.
- Rage MP: установка RAGE Multiplayer (автоматическое скачивание официального установщика или локальный `.exe`), настройка путей игры в реестре префикса, запуск `updater.exe` через общий Proton.
- Для Rage MP профиль производительности, GameMode и поле «Аргументы» скрыты и не участвуют в установке и запуске.
- Локальный установщик можно указать в «Настройках» для обеих игр; если поле пустое, установщик скачивается автоматически.
- Rage MP запускается через фоновый supervisor: он сбрасывает префикс перед стартом, ждёт появления лаунчера RAGE MP (не перезапускает его, пока вы не нажмёте Play) и следит за `launcher.log` RGL: при зависании после `selfupdate` или ошибке `Steam is not initialized` сам перезапускает лаунчер (до 3 попыток).
- Логи хранятся в `~/.local/state/rp-launcher-linux/logs`, содержат в имени `majestic` или `rage-mp` и автоматически удаляются через 7 дней (активные логи не трогаются).
- Интерфейс на русском и английском.

## Требования

- Linux с установленным Steam (не Flatpak)
- Grand Theft Auto V, установленная через Steam и хотя бы раз запущенная
- `protontricks` (не Flatpak)
- `gcc` для сборки шима русской раскладки
- `Proton - Experimental`, установленный в Steam

## Сборка и запуск

```bash
./build
./dist/rp-launcher-linux
```

Или из исходников:

```bash
python3 -m venv .venv
.venv/bin/pip install -r src/requirements.txt
.venv/bin/python src/app/app.py
```
