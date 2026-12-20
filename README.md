# Local AI Lab

Открытая база знаний о локальном инференсе LLM, модульных рабочих станциях и эффективности оборудования. Цель — квалифицировать бюджетную станцию с одной GPU на старте и двумя GPU в основной конфигурации Tier 2. Tier 3 необязателен; расширение только после измеренного ограничения Tier 2.

**Проектные рамки:** старт до 100 000 RUB; одна GPU на старте, ровно две в основной конфигурации; предпочтение односокетной платформе; предельная расчетная мощность станции 1000 W AC, не гарантия безопасности электросети. Никаких персональных данных, приватных документов и исходных скриншотов объявлений в публичном репозитории.

## Навигация

**[Сравнение сборок и расчёт контекста по бюджетам](docs/station_analysis.md)** · [Справочник совместимости](docs/station_compat.md) · [Замеры CPU и GPU](docs/station_hybrid.md) · [Проверка классификации](docs/station_classification.md)

**Станция до 100 000 ₽** · [Последний автоматический расчёт](https://github.com/dancyuser/local-ai-lab/blob/codex/avito-incoming-20261217/reports/avito-station.md) · [История цен по дням](https://github.com/dancyuser/local-ai-lab/blob/codex/avito-incoming-20261217/reports/avito-price-history.json) · [Контрольный срез этой ветки](reports/avito-station.md)

[Как считаются цены и восстанавливаются пропуски](docs/avito-price-history.md) · [Проверка комплектов](docs/avito-kit-review-2026-12-20.md) · [Методика и источники замеров GPU](benchmarks/affordable/README.md)

Расчёт обновляется при успешной публикации с компьютера сборщика. Сверяйте дату последнего наблюдения. Для локальной проверки выполните `python scripts/avito_publish.py --reports-only`. Добавление `--publish` отправляет только два отчёта в ветку данных.

| Раздел | Содержимое |
|---|---|
| [hardware](hardware/registry.json) | Кандидаты GPU и платформ |
| [marketplace](marketplace/registry.json) | Обезличенные наблюдения цен |
| [models](models/registry.json) | Модели, артефакты и квантизации |
| [engines](engines/registry.json) | Движки и инструменты |
| [optimizations](optimizations/registry.json) | Методы оптимизации |
| [benchmarks](benchmarks/registry.json) | Численные результаты и ограничения |
| [builds](builds/tiers.json) | Tier 0–3 и X |
| [compatibility](compatibility/matrix.json) | Гипотезы запуска |
| [power](power/README.md) | Расчет мощности |
| [procurement](procurement/README.md) | Приоритет закупок |
| [sources](sources/registry.json) | Первичные и вторичные источники |
| [decisions](decisions/0001-baseline.md) | Архитектурные решения |
| [methodology](docs/methodology.md) | Схема данных и верификация |
| [scripts](scripts/validate.py) | Проверка структуры реестров |

Реестры JSON — канонический источник; неизвестные численные значения — null. Оценка совместимости не означает успешно выполненный запуск. Исторические результаты не перезаписываются. Данные актуализируются по датированным наблюдениям.

## Правила
Новые материалы связываются с первоисточником, конкретным артефактом, движком и условиями измерений. Отдельно хранятся авторские заявления, независимые измерения и собственные тесты. Инструменты ИБ оцениваются только в законных изолированных лабораторных сценариях. Не запускать сторонние установщики, драйверные патчи и агентные сценарии без анализа кода.

## Current research

- [Source review 2026-12-11](docs/source-review-2026-12-11.md)
- [Research backlog](docs/backlog.md)

- [Source review 2026-12-12](docs/source-review-2026-12-12.md)
- [Defensive datasets](datasets/registry.json)

- [ADR 0002: Endgame-first](decisions/0002-endgame-first.md)

- [Avito search and evaluation guide](procurement/avito-playbook.md)
- [Avito query registry](procurement/avito-watchlist.json)
- [ADR 0006 — right-sized RAM](decisions/0006-right-sized-ram.md)

- [ADR 0007 — market-driven platform qualification (proposed)](decisions/0007-market-platform-qualification.md)

- [GPU and motherboard market review 2026-12-13](docs/gpu-market-2026-12-13.md)

- [Retail component and SSD compatibility review 2026-12-13](docs/retail-components-2026-12-13.md)

- [Qwen4 35B-A3B external GPU benchmark review 2026-12-14](docs/gpu-tier-list-qwen4-2026-12-14.md)

- [Community benchmark pipeline](benchmarks/community/README.md) — normalized SQLite, reproducible source snapshots, import and analytics.

- [Community platform analysis and second intake](docs/community-platform-review-2026-12-14.md) — 802 run records, 8,605 metric rows, staged custom reports and comparable-build cohorts.

- [Volta and benchmark qualification, forecasting, BOM audit](docs/volta-qualification-2026-12-14.md) — [third intake manifest](benchmarks/community/qualification-intake-2026-12-14.json), 9,296 metrics; 826 staged samples; six numeric priority-source reviews; no purchase-ready BOM.

- [Roadmap step 1: durable full-corpus replay and schema contract](docs/data-stabilization-2026-12-14.md)
- [SAGE, MLX, Splash, oMLX and serving runtime review](docs/unified-memory-and-sage-2026-12-14.md)

- [Stage 2 qualification: first incremental pass](docs/stage2-qualification-2026-12-14.md)

- [Stage 2 follow-up, local harness and BOM planning](docs/stage2-lab-bom-2026-12-14.md)

- [Local lab v2: inventory, memory feasibility, native runtime benchmark](docs/lab-v2-2026-12-14.md)

- [Lab v3: artifact inspection, optimization matrix, controlled experiments](docs/lab-v3-2026-12-14.md)

- [Performance prediction pilot: feature ledger, roofline, grouped validation and native llama-bench](docs/performance-prediction-2026-12-14.md)

- [BOM optimizer v1 and upstream integration](docs/bom-optimizer-2026-12-14.md)

- [Compatibility, interconnect and staged upgrade graph](docs/compatibility-upgrades-2026-12-14.md)

- [Lifecycle optimization: resale, replacement inventory and cash flow](docs/lifecycle-resale-2026-12-14.md)

- [Multi-GPU power scenarios and interconnect profiling](docs/multigpu-power-2026-12-14.md)


- [ADR 0008 — Tier 2 first](decisions/0008-tier2-first.md)
- [Two-GPU planning and evidence coverage](docs/tier2-first-2026-12-14.md)

- [Tier 2 qualification: professional GPU and workload campaign](docs/tier2-qualification-2026-12-14.md)

- [Public runtime research: single GPU and Turing alternatives](docs/public-runtime-review-2026-12-14.md)

- [Market Watch and purchase acceptance](docs/market-watch.md)
