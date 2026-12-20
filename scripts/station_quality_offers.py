"""Compare portable offer-intent classifiers on synthetic examples, independent of live stores."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = "station-offers-v1"
RULE_MODULES = ("avito_offer_types.py", "avito_quality.py", "avito_preliminary.py")
EXAMPLES = {
    "avito": ("RTX 3090 без чипа, 8000 руб.", "", "broken"),
    "fault_body": ("Видеокарта NVIDIA RTX 3060", "Не запускается, нет изображения.", "broken"),
    "fault_artifacts": ("RTX 3090", "При нагрузке выдает артефакты.", "broken"),
    "fault_repair": ("Видеокарта под восстановление", "RTX 3090, отсутствует GPU.", "broken"),
    "bare_board": ("RTX 3060 на запчасти", "На запчасти, снято охлаждение.", "parts"),
    "donor": ("Донор RTX 3090", "Продается на разбор.", "parts"),
    "box_title": ("Пустая коробка от RTX 3090", "Только упаковка.", "box"),
    "box_text": ("RTX 3060 12 ГБ", "Только коробка от карты, без видеокарты.", "box"),
    "good_box": ("RTX 3090", "Полностью рабочая, в комплекте родная коробка.", "product"),
    "good_negation": ("Видеокарта RTX 3060", "Без дефектов, неисправностей нет.", "product"),
    "good_cpu": ("Процессор Xeon E5-2680 v4", "Продам процессор, полностью исправен.", "product"),
    "good_ram": ("Оперативная память 16 ГБ DDR4", "Серверный модуль, проверен.", "product"),
    "kit": ("X99 + Xeon E5-2670 v3", "Цена за весь комплект.", "bundle"),
    "ram_kit": ("Память DDR4 4x16GB", "Набор из 4 планок, вместе.", "bundle"),
    "multi": ("Видеокарты NVIDIA", "RTX 3060 — 32000 руб.\nRTX 3090 — 96000 руб.", "multi"),
    "unknown": ("Видеокарта RTX 3090", "Проверить не на чем.", "unclear"),
    "computer": ("Системный блок с RTX 3090", "Вместе с процессором, корпусом и ОЗУ.", "system"),
    "cable": ("Кабель для RTX 3090", "Только кабель питания.", "accessory"),
    "service": ("Ремонт видеокарт RTX 3060", "Замена чипа.", "service"),
    "wanted": ("Куплю видеокарту RTX 3090", "Рассмотрю предложения.", "wanted"),
}


def scores(predictions):
    if set(predictions) != set(EXAMPLES):
        raise ValueError("Incomplete offer probes")
    bad = [key for key, (_, _, label) in EXAMPLES.items()
           if label != "product" and predictions[key] == "product"]
    return {"correct": sum(predictions[key] == label for key, (_, _, label) in EXAMPLES.items()),
            "false_products": bad, "avito": predictions["avito"]}


def code_hashes():
    """Normalize Git checkout line endings, preserve meaningful code changes."""
    return {name: hashlib.sha256((ROOT/"scripts"/name).read_text(encoding="utf-8")
                                 .encode("utf-8")).hexdigest()
            for name in RULE_MODULES + ("station_quality_offers.py",)}


def compare(folder):
    import avito_offer_types as offers

    results = []
    seen = set()
    for role, filename in (("active", "offer-model.json"), ("previous", "learning/previous.json"),
                           ("candidate", "learning/candidate.json"), ("candidate-v2", "learning/candidate-v2.json")):
        path = folder / filename
        if not path.is_file():
            continue
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest in seen:
            continue
        seen.add(digest)
        model = json.loads(raw)
        responses = {key: offers.classify(title, body, model) for key, (title, body, _) in EXAMPLES.items()}
        results.append(dict(role=role, sha256=digest,
                            model={key: x["model"] for key, x in responses.items()},
                            pipeline={key: x["kind"] for key, x in responses.items()},
                            unsupported_classes=sorted({x[-1] for x in EXAMPLES.values()} - set(model["classes"]))))
    return dict(version=VERSION, code_sha256=code_hashes(), profiles=results)


def summarize(record):
    if record["version"] != VERSION:
        raise ValueError("Unknown offer probe version")
    return [dict(role=x["role"], cases=len(EXAMPLES), model=scores(x["model"]),
                 model_sha256=x["sha256"], matches_current_code=record["code_sha256"] == code_hashes(),
                 pipeline=scores(x["pipeline"]), unsupported_classes=x["unsupported_classes"])
            for x in record["profiles"]]


if __name__ == "__main__":
    profile = compare(ROOT/"private/avito")
    directory = ROOT/"private/station-quality"
    directory.mkdir(parents=True, exist_ok=True)
    (directory/"offers.json").write_text(json.dumps(profile, indent=2)+"\n", encoding="utf-8")
    print(json.dumps(summarize(profile), indent=2))
