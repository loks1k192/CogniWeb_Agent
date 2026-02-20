# CLAUDE.md

Этот файл предоставляет инструкции для Claude Code при работе с данным репозиторием.

## Обзор проекта

CogniWeb_Agent — автономный агент для управления браузером, написанный на Python. Использует Playwright для автоматизации браузера и LLM-модели (через OpenRouter API) для принятия решений. Реализует конвейер Plan → Execute → Verify для автономной навигации и взаимодействия с сайтами.

**Стек:** Python 3.10+, Playwright, Pydantic v2, OpenAI SDK, OpenRouter API

## Команды разработки

### Установка
```bash
pip install -r requirements.txt
playwright install chromium
cp .env.example .env
```

### Запуск
```bash
python main.py
```

### Тесты
```bash
pip install -r requirements-dev.txt
pytest tests/ -v
```

## Архитектура

### Слоистая структура
```
src/
├── config/              # Pydantic BaseSettings, типизированная конфигурация
├── core/                # Доменные модели (AgentAction, Plan, PlanStep, VerificationResult, TaskResult)
├── infrastructure/      # BrowserService (Playwright), LLMService (OpenRouter)
├── agent/               # Трёхзвенный конвейер + тонкий оркестратор
│   ├── orchestrator.py  # Тонкий координатор (~120 строк): цикл plan → execute → verify
│   ├── planner.py       # PlannerAgent: декомпозиция задачи в 2–8 шагов PlanStep (1 вызов LLM)
│   ├── executor.py      # ExecutorAgent: ReAct-цикл в рамках одного шага
│   └── verifier.py      # VerifierAgent: оценка успеха после шага (1 вызов LLM)
├── security/            # SecurityGateway: подтверждение в терминале перед критичными действиями
└── utils/               # DOMProcessor: инъекция JavaScript в живой DOM
```

### Ключевые паттерны

**Dependency Injection**: все сервисы получают зависимости через конструктор. Ничто не инициализируется внутри бизнес-логики — обеспечивает лёгкое мокирование в тестах.

**Context Managers**: BrowserService и LLMService используют `async __aenter__`/`__aexit__` для гарантированной очистки ресурсов и предотвращения зомби-процессов браузера.

**Async/Await**: все I/O-операции асинхронны по всей кодовой базе.

**Pydantic Validation**: конфигурация использует BaseSettings для типобезопасной валидации. Все ответы LLM валидируются через Pydantic-модели до использования.

### Точка входа (`main.py`)
- Обработка сигналов (SIGINT/SIGTERM) через класс GracefulShutdown
- Предотвращение зомби-процессов браузера при выходе
- Запрос задачи и опционального стартового URL, делегирование AgentOrchestrator

### AgentOrchestrator (`src/agent/orchestrator.py`)
- Тонкий координатор: никакой логики принятия решений
- Инстанцирует под-агентов и SecurityGateway через constructor injection
- Метод `run(task, starting_url)`: цикл Plan → для каждого шага Execute → Verify → опциональный retry

### PlannerAgent (`src/agent/planner.py`)
- Один вызов LLM с температурой 0.2 (лёгкая творческая нотка для декомпозиции)
- Никаких знаний о конкретных сайтах; создаёт generic `Plan` с объектами `PlanStep`
- Каждый `PlanStep` содержит `description` и `success_criteria`

### ExecutorAgent (`src/agent/executor.py`)
- Реализует ReAct-цикл (Observe → Think → Act) в рамках одного `PlanStep`
- Использует OpenAI function calling (`tool_choice="required"`) для структурированного вывода `AgentAction`
- Доступен JSON-фолбэк для моделей без поддержки инструментов (`USE_FUNCTION_CALLING=false`)
- Ведёт историю разговора; обрезает до последних N сообщений для вписывания в контекстное окно
- Детектирование зацикливания: `LoopDetectedError` при `loop_detection_window` идентичных провалах подряд или `max_identical_states` последовательных провалах любых действий
- Детектирует CAPTCHA и приостанавливается для ручного решения
- SecurityGateway.check_action() вызывается перед каждым действием

### VerifierAgent (`src/agent/verifier.py`)
- Отдельный лёгкий вызов LLM с независимым контекстом (без истории executor'а)
- Возвращает `VerificationResult` с полями `success`, `confidence`, `should_retry`, `retry_hint`
- Fast-path: пропускает LLM, если executor завершился с `LoopDetected`, `UserCancelled` или `MaxActionsExceeded`

### SecurityGateway (`src/security/gateway.py`)
- Перехватывает каждое действие до исполнения
- Определяет критичные действия: URL оплаты/checkout, клики на submit/delete/pay, поля с чувствительными данными
- При критичном действии: предупреждение в терминале, запрос `yes`/что угодно другое = отмена
- Полностью отключается через `SECURITY_CONFIRMATION_ENABLED=false`

### BrowserService (`src/infrastructure/browser.py`)
- Context manager для очистки ресурсов
- Stealth-режим через `playwright-stealth`
- Человекоподобный ввод с настраиваемым случайным джиттером (`TYPING_SPEED_MIN` / `TYPING_SPEED_MAX`)
- Автоснимки (скриншот + HTML-дамп) при критичных ошибках
- Retry-логика с экспоненциальным откатом
- Обработка strict mode: фолбэк на `.first` при неуникальных селекторах
- Персистентный контекст браузера в `./browser_data/` (cookies, localStorage между запусками)

### LLMService (`src/infrastructure/llm.py`)
- AsyncOpenAI клиент, настроенный на OpenRouter
- Retry через библиотеку tenacity
- `generate_action()`: основной путь через function calling; фолбэк через JSON-извлечение
- `generate_plan()`: простой JSON-вызов, возвращает валидированный `Plan`
- `verify_step()`: function calling с схемой VERIFY_TOOL, возвращает `VerificationResult`
- Отслеживание использования токенов на каждый вызов

### DOMProcessor (`src/utils/dom.py`)
- Инжектирует JavaScript для пометки интерактивных элементов атрибутами `data-agent-id`
- Возвращает элементы, отсортированные по позиции в viewport (сверху вниз)
- Приоритизирует видимые, кликабельные элементы; читает aria-label, placeholder, title
- Ограничивает вывод `DOM_ELEMENT_LIMIT` элементами на наблюдение

## Конфигурация

### Обязательные переменные .env
- `OPENAI_API_KEY`: API-ключ OpenRouter (обязателен; валидируется против placeholder-значений)
- `API_BASE_URL`: endpoint OpenRouter (по умолчанию `https://openrouter.ai/api/v1`)
- `MODEL_NAME`: используемая модель (по умолчанию `upstage/solar-pro`)

### Настройки браузера
- `HEADLESS`: без видимого окна (по умолчанию `false`)
- `SLOW_MO`: задержка мс между действиями браузера (по умолчанию `50`)
- `ENABLE_STEALTH`: защита от fingerprinting через playwright-stealth (по умолчанию `true`)
- `TYPING_SPEED_MIN` / `TYPING_SPEED_MAX`: диапазон задержки нажатий (по умолчанию `50` / `150`)

### Настройки агента
- `MAX_STEPS`: суммарный бюджет действий (по умолчанию `50`)
- `RATE_LIMIT_SECONDS`: минимальный интервал между вызовами LLM (по умолчанию `15.0`)
- `DOM_ELEMENT_LIMIT`: максимум элементов на наблюдение (по умолчанию `50`)
- `MAX_WAIT_SECONDS`: ограничение инструмента `wait()` (по умолчанию `30.0`)
- `USE_FUNCTION_CALLING`: OpenAI tool calling vs JSON-фолбэк (по умолчанию `true`)
- `SECURITY_CONFIRMATION_ENABLED`: подтверждение критичных действий (по умолчанию `true`)
- `TEMPERATURE`: температура LLM для executor'а (по умолчанию `0.1`)
- `MAX_TOKENS`: максимум токенов в ответе LLM (по умолчанию `2000`)

### Детектирование зацикливания
- `LOOP_DETECTION_WINDOW`: количество последовательных провалов на одной цели для `LoopDetectedError` (по умолчанию `3`)
- `MAX_IDENTICAL_STATES`: количество последовательных провалов любых действий для `LoopDetectedError` (по умолчанию `5`)

## ReAct-инструменты

ExecutorAgent вызывает 11 инструментов через `AgentAction`:
1. `navigate(url)` — перейти по URL
2. `click_element(element_id)` — кликнуть по ID наблюдения
3. `type_text(element_id, text, press_enter)` — ввести текст в поле
4. `select_option(element_id, value)` — выбрать значение в dropdown
5. `scroll_page(direction)` — прокрутить вверх/вниз
6. `take_screenshot()` — снять скриншот
7. `wait(seconds)` — пауза для обновления страницы (ограничена `MAX_WAIT_SECONDS`)
8. `go_back()` — вернуться назад в истории
9. `query_dom(query)` — поиск по ключевым словам в текущем наблюдении
10. `store_context(key, value)` — сохранить данные между шагами
11. `done(summary)` — сигнал завершения шага

Все 11 инструментов определены как OpenAI function-схемы в `AGENT_TOOLS` в `src/infrastructure/llm.py`.

## Логика детектирования зацикливания

Система различает два типа:
- **Реальные зависания**: одно действие на одной цели провалилось подряд `loop_detection_window` раз → `LoopDetectedError`
- **Транзиентные ошибки**: невалидный ID элемента из-за смены страницы → трактуется как ошибка, не зависание

**Отдельная проверка**: любые `max_identical_states` последовательных действий все провалились → `LoopDetectedError`

История обрезается до `max(loop_detection_window, max_identical_states)`, чтобы обе проверки всегда имели достаточно данных.

Сигнатура действия: `(tool, element_id_or_url, success)`

## Обработка ошибок

Иерархия исключений в `src/core/exceptions.py`:
```
AgentBaseException
├── ConfigurationError
├── NetworkError
├── BrowserError
├── SelectorError
├── ActionError
├── ValidationError
├── LLMError
├── LoopDetectedError
├── CaptchaDetectedError
├── TimeoutError
└── AgentCriticalError  # Вызывает автоснимки (скриншот + HTML-дамп)
```

## Тесты

Тесты находятся в `tests/`:
- `tests/test_agent_core.py`: усечение истории ExecutorAgent, детектирование зацикливания, схема function calling, валидация Pydantic-моделей
- `tests/test_security.py`: детектирование критичных действий в SecurityGateway, flow подтверждения, отключенный режим

Все тесты используют моки браузера/LLM — реальных вызовов API и запуска браузера нет.

Запуск: `pytest tests/ -v`

## Важные детали

- Валидация API-ключа при старте предотвращает попадание placeholder-значений в API
- Валидация URL блокирует протоколы `javascript:`, `data:`, `file:`
- Защита от fingerprinting: stealth-режим + человекоподобные задержки набора + slow_mo
- Персистентная сессия в `./browser_data/` — авторизация сохраняется между запусками
- Снимки ошибок сохраняются в `./screenshots/`
- Структурированное логирование в `agent.log` и stdout
