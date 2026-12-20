# Инженерная проверка станции

Проверка охватывает 17 плат. `check_station(parts)` принимает точные названия из каталога или идентификаторы. `engineering(parts, evidence, reserve_pct=20)` дополняет её фактами о конкретной сборке. Применяется политика одного сокета и обычных слотов GPU без райзеров. Статус `incompatible` означает конфликт требований или выход за рамки этой политики. При отсутствии конфликта статус остаётся `unknown`, пока не проверены экземпляр платы, BIOS, QVL, охлаждение и конфигурация слотов. Покупка автоматически не одобряется.

## Справочники и точность идентификации

[Карточки моделей](../datasets/station_compat.json) дополняют [базовые данные](../compatibility/boards-2026-12-14.json). Идентификаторы S… разрешаются через [реестр источников](../sources/registry.json), остальные ключи — через `source_urls` в карточках. `report()` возвращает ссылки, платы, компоненты и совместимую с первой версией карточку X10SRL-F. Каждый блок ограничений привязан к указанным производителем модели или версии. Для MR9D Plus пока доступен только [магазин](https://www.machiniststore.com/shop/machinsit-x99-mr9d-plus-motherboard/), поэтому не считаем подтверждёнными разводку слотов и поддержку RDIMM. Для остальных плат первичные материалы приведены ниже. Вспомогательные ссылки прежнего справочника сохраняются отдельно в том же списке источников.

| Плата | Что существенно для подбора |
|---|---|
| [Huananzhi X99-F8](https://www.huananzhi.com/en/list_6/34.html) и [GAMING V6.0](https://huananzhi.com/en/list_6/640.html) | Две отдельные карточки. На обеих 8×32 ГБ DDR4, C612, 6 фаз по паспорту. Модули 64 ГБ требуют отдельного подтверждения. Два NVMe работают с разными поколениями PCIe. |
| [X99-F8D](https://www.huananzhi.com/en/list_6/37.html) и [X99-F8D PLUS V1.2](https://www.huananzhi.com/en/list_6/115.html) | Два сокета, 256 и 512 ГБ соответственно. У обеих плат разъём M.2 в режиме SATA занимает канал sSATA. Для базовой F8D требуется полное имя с маркой. |
| [X99-QD4](https://www.huananzhi.com/en/list_6/41.html) | Q87/Z87, четыре слота DDR4, до 128 ГБ, один штатный x16. По названию X99 нельзя определить чипсет. |
| [X99-TF](https://www.huananzhi.com/en/list_6/33.html) и [GAMING V6.0](https://www.huananzhi.com/list_6/647.html) | Четыре DDR3 или четыре DDR4. Совместное использование поколений запрещено. Для GAMING третий длинный разъём имеет четыре электрические линии. |
| [X99-T8](https://www.huananzhi.com/en/list_6/109.html) и [GAMING V6.0](https://www.huananzhi.com/en/list_6/639.html) | Только DDR3. Нужен совместимый контроллер памяти в конкретном CPU. |
| [Supermicro X10SRL-F](https://www.supermicro.com/en/products/motherboard/X10SRL-F) и [X10SRi-F](https://www.supermicro.com/en/products/motherboard/X10SRi-F) | До 145 Вт TDP. Для v4 нужен BIOS от 2.0. Два механических x16 с электрическими x8 у SRL и один x16 у SRi. Проверяется размер RDIMM или LRDIMM и [рекомендуемая расстановка DIMM](https://www.supermicro.com/support/resources/memory/X10_UP_memory%20conf_guide.pdf#page=5). |
| [X10DRL-i](https://www.supermicro.com/en/products/motherboard/X10DRL-i) | Два сокета. Ограничения памяти отличаются от SRL и SRi. |
| [H11SSL-i](https://www.supermicro.com/en/products/motherboard/H11SSL-I) | Для EPYC 7002, модулей 256 ГБ, объёма свыше 1 ТБ и работы выше 2666 МТ/с нужна PCB 2.x. Номинал на этикетке модуля не доказывает рабочую частоту. EPYC 7003 отсутствует в перечне. |
| [H12SSL-i](https://www.supermicro.com/en/products/motherboard/H12SSL-i) | Для 7003 [BIOS от 2.0](https://www.supermicro.com/manuals/motherboard/EPYC7000/MNL-2314.pdf#page=3), при 3D V-Cache от 2.3. Автоматическая проверка требует известный CPU из реестра. Восемь каналов требуют соответствующего заполнения. |
| [ROMED8-2T](https://www.asrockrack.com/general/productdetail.asp?Model=ROMED8-2T) | Использование штатных OCuLink конфликтует с режимами x8 или x16 SLOT2. Проверить джамперы и подключение накопителей. |
| [KRPA-U16](https://servers.asus.com/products/detail/overview/KRPA-U16) | Разъём x24 требует специального адаптера. В справочнике сохранены ограничения PCIE3/4 и расхождения по PCIE1. |

Указанная в названии версия, например V6.0, не подтверждает маркировку продаваемого экземпляра. Для неё нужен отдельный факт `board_revision` с фотографией PCB, а для прошивки — отдельный `bios`. Похожее имя, сокращённый поисковый маршрут и номер редакции руководства не заменяют эти данные. Для плат без опубликованной привязки к PCB сохраняется ручная сверка. У X99-TF поле `dimm_slots` задаёт одновременно применимое число модулей. Ширина PCIe относится к паспортной конфигурации. Фактическую одновременную работу двух карт необходимо проверить под нагрузкой.

## Пример проверки

```python
from scripts.station_compat import engineering

parts = dict(board="Supermicro H11SSL-i", cpu="EPYC 7302P",
             gpu="RTX 3060 12GB", ram="DDR4 RDIMM 4x32GB 3200",
             psu="Corsair RM850x", cooler="Noctua NH-U14S TR4-SP3")
evidence = {
    "board_revision": {"value": "1.01", "confidence": "observed", "source": "fixture/pcb"},
    "other_dc_w": {"value": 100, "confidence": "observed", "source": "fixture/power"}
}
result = engineering(parts, evidence)
assert "requires_pcb_2x" in result["errors"]
assert result["scenario"]["target_w"] == 510
```

Каждый факт требует источник и уровень `manufacturer` или `observed`. Входные документы автоматически не проверяются. Сведения продавца без подтверждения нельзя помечать наблюдениями. Отсутствие данных остаётся неизвестным. Булево False у проверок означает нарушение. Дополнительные поля включают `dimm_slots_used` (список A1, B1 и т. д.), `operating_mt_s`, `oculink_count` и `slot2_mode`. Размеры указываются в мм, номера слотов начинаются с единицы, ширина карты в слотах отсчитывается к бо́льшим номерам. `gpu_min_lanes` и `gpu_min_generation` задают требования задачи, `gpu_available_min_lanes` и `gpu_available_min_generation` — доступный режим при полной установке устройств. Количество разъёмов питания указывается на всю систему.

Расчёт постоянного тока суммирует TDP CPU, паспортную мощность карт и `other_dc_w` остальных устройств. Надбавка 20% задаётся пользователем для сравнения вариантов. Для [RTX 3090](https://www.nvidia.com/en-gb/geforce/graphics-cards/30-series/rtx-3090-3090ti/) используется базовое значение 350 Вт. Вариант партнёра может отличаться. Для точных моделей БП и кулеров ссылки даны в карточках. Мощность, число независимых кабелей, посадку кулера с учётом типа рамки сокета, положение вентиляторов, пиковые нагрузки и температуру проверяют отдельно. Поддержка модели кулера по сокету сама по себе не подтверждает комплектность крепежа.

Для [DeepCool PQ1000G](https://www.deepcool.com/download/pdf/PQ_G.pdf#page=15) используется 1000 Вт. У [Montech Air 903 Max](https://www.montechpc.com/air-903-max) паспортные пределы составляют 180 мм для кулера и 400 мм для карты. Карточка [Snowman MT6-V3](https://www.snowmanpc.com/productinfo/1492083.html) подтверждает шесть тепловых трубок и 120-мм вентилятор. Высота и наличие подходящего крепления остаются неизвестны.
