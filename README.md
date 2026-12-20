# 🎭 RP Launcher Linux

Графическое приложение для установки, патча и запуска **Majestic RP** и **RAGE Multiplayer** на Linux.

## ⭐ Возможности

- В разделе "Главная" выбирается мультиплеер (проект): **Rage MP** или **Majestic RP** (список на дополнение можно отправить в [Discord сервер](https://discord.gg/VWnqU9mcy)).
- Установка в один клик: Proton (RCX fix, battery fix), `steam://` handler, DllOverrides (firewallapi.dll для Rage MP), фикс русской раскладки и эмодзи.
- Индивидуальные особенности Majestic RP: отдельная установка PowerShell в префикс, работающая "Россия Онлайн", рекомендуемый профиль производительности, GameMode, кастомные флаги запуска, CEF переключатель.
- Установщики лаунчеров скачиваются автоматически. Однако локальный установщик можно указать в "Настройках"; если поле пустое, установщик скачивается автоматически.
- Rage MP запускается через фоновый supervisor: он сбрасывает префикс перед стартом, ждёт появления лаунчера RAGE MP (не перезапускает его, пока вы не нажмёте Play) и следит за `launcher.log` RGL: при зависании после `selfupdate` или ошибке `Steam is not initialized` сам перезапускает лаунчер (до 3 попыток).
- Логи хранятся в `~/.local/state/rp-launcher-linux/logs`, содержат в имени запускаемый лаунчер (`majestic` или `rage-mp`) и автоматически удаляются через 7 дней.

## 🔨 Требования

- Linux с установленным Steam (не Flatpak)
- Grand Theft Auto V, установленная через Steam и хотя бы раз запущенная

## ▶️ Запуск

### 🚀 Быстрый старт:
```bash
mkdir -p ~/rp-launcher-linux
curl -fSL -o ~/rp-launcher-linux/rp-launcher-linux https://github.com/qustsubush/rp-launcher-linux/releases/latest/download/rp-launcher-linux
chmod +x ~/rp-launcher-linux/rp-launcher-linux
~/rp-launcher-linux/rp-launcher-linux
```
### ✉️ Сборка из src:
```bash
git clone https://github.com/qustsubush/rp-launcher-linux.git
cd rp-launcher-linux
./build
chmod +x ./dist/rp-launcher-linux
./dist/rp-launcher-linux
```

## 🧭 Как пользоваться

1. Выберите мультиплеер (проект) для игры в разделе **"Главная"**
2. Откройте раздел **"Установка"** и нажмите **"Установить"**. Если приложение попросит пакеты, выполните показанную команду в терминале.
3. Дождитесь, пока все шаги получат отметку ✓.
4. Перейдите в раздел **"Главная"** и нажмите **"Играть"**.

### Что внутри программы:

| Раздел | Что внутри |
| --- | --- |
| Главная | Запуск и остановка мультиплеера (лаунчера проекта), выбор мультиплеера (проекта), папка логов |
| Установка | Шаги установки, список недостающих пакетов, профиль производительности (Для Majestic RP), GameMode (Для Majestic RP) и др. |
| Настройки | Язык интерфейса, путь к установщику лаунчера, аргументы запуска (Для Majestic RP) |
| Дополнительно | Рекомендуемые настройки производительности (Для Majestic RP), GameMode (Для Majestic RP), Отключение CEF (Для Majestic RP), создание ярлыка в меню приложений, Debug режим |
| О программе | Версия приложения и ссылки на GitHub и медия разработчиков |

## ☕ Поддержать проект

Если этот инструмент оказался для вас полезным, вы можете поддержать его разработку. Любая сумма помогает уделять больше времени улучшению проекта и исправлению багов.

- [Donatty](https://donatty.com/qustsubush)

## 💬 Связь

- Если возникли проблемы, напишите в Discord: `qustsu`
- [Discord-сервер разработчика](https://discord.gg/BWVQUUsXE3)
- [Youtube канал разработчика](https://www.youtube.com/@qustgta5)

## 🙏 Особая благодарность

- [majestic-rp-linux-runner](https://github.com/digitalhorizongroup/majestic-rp-linux) ветераны линукс сообщества Majestic RP.
- Emoji artwork: Twemoji (Twitter, Inc. and contributors), CC-BY 4.0; font: Mozilla twemoji-colr, Apache 2.0.