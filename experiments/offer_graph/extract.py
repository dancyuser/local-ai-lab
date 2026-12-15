"""Evidence-bound extraction for the closed synthetic corpus."""

import hashlib
import json
import re


REGISTRY = {
    'RTX 3090 24GB': ('gpu', 'rtx3090-24'),
    'RTX A5000 24GB': ('gpu', 'rtxa5000-24'),
    'EPYC 7302P': ('cpu', 'epyc7302p'),
    'H12SSL-i': ('board', 'h12ssl-i'),
    'RDIMM 32GB': ('memory', 'rdimm32'),
    'RDIMM 64GB': ('memory', 'rdimm64'),
    'KC3000 2TB': ('ssd', 'kc3000-2'),
}
CONTACT = re.compile(r'[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}|(?:\+7|8)[ ()-]*\d{3}[ ()-]*\d{3}[ -]*\d{2}[ -]*\d{2}')
CHOICE = 'На выбор:'
PREFIX = re.compile(r'^Вариант [A-Z]: ')


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value):
    return hashlib.sha256(encode(value).encode('utf-8')).hexdigest()


def sanitize(value):
    if not isinstance(value, str) or len(value) > 6000:
        raise ValueError('invalid fixture text')
    return CONTACT.sub('[контакт]', value.replace('\r\n', '\n'))


def obj(**properties):
    return {'type': 'object', 'properties': properties, 'required': list(properties), 'additionalProperties': False}


def enum(*values):
    return {'type': 'string', 'enum': list(values)}


def array(items, max_items):
    return {'type': 'array', 'items': items, 'maxItems': max_items}


TEXT = {'type': 'string', 'minLength': 1, 'maxLength': 6000}
OFFSET = {'type': 'integer', 'minimum': 0, 'maximum': 6000}
COUNT = {'type': ['integer', 'null'], 'minimum': 1, 'maximum': 999}
MONEY = {'type': ['integer', 'null'], 'minimum': 1, 'maximum': 9_999_999_900}
SPAN = obj(source=enum('body', 'headline'), start=OFFSET, end=OFFSET, quote=TEXT)
COMPONENT = obj(role=enum(*(sorted({r for r, _ in REGISTRY.values()}))),
                sku=enum(*(sku for _, sku in REGISTRY.values())), quantity={**COUNT, 'type': 'integer'},
                condition=enum('new', 'used', 'unknown'), evidence=SPAN)
PRICE = obj(kind=enum('exact', 'from', 'range', 'deposit', 'delivery', 'quote'),
            low_kopeks=MONEY, high_kopeks=MONEY, unit=enum('unit', 'lot', 'bundle', 'unknown'),
            minimum_quantity=COUNT, delivery=enum('included', 'excluded', 'unknown'),
            eligibility={'type': ['string', 'null'], 'maxLength': 100}, evidence=SPAN)
SCHEMA = obj(variants=array(obj(anchor=SPAN, alternative={**SPAN, 'type': ['object', 'null']},
                                components=array(COMPONENT, 12), prices=array(PRICE, 12)), 8))


def check_shape(value, schema):
    """Validate the bounded JSON Schema subset used by SCHEMA."""
    kinds = schema['type']
    if isinstance(kinds, str):
        kinds = [kinds]
    actual = {dict: 'object', list: 'array', int: 'integer', str: 'string', type(None): 'null'}.get(type(value))
    if actual not in kinds:
        raise ValueError('schema type')
    if actual == 'object':
        if value.keys() != schema['properties'].keys():
            raise ValueError('schema keys')
        for key, spec in schema['properties'].items():
            check_shape(value[key], spec)
    elif actual == 'array':
        if len(value) > schema['maxItems']:
            raise ValueError('schema array length')
        for item in value:
            check_shape(item, schema['items'])
    elif actual == 'integer' and not schema['minimum'] <= value <= schema['maximum']:
        raise ValueError('schema integer bounds')
    elif actual == 'string':
        if not schema.get('minLength', 0) <= len(value) <= schema.get('maxLength', 6000):
            raise ValueError('schema string length')
        if 'enum' in schema and value not in schema['enum']:
            raise ValueError('schema enum')


def span(text, start, quote, source='body'):
    return {'source': source, 'start': start, 'end': start + len(quote), 'quote': quote}


def validate_span(evidence, text, source):
    start, end = evidence['start'], evidence['end']
    if evidence['source'] != source or not 0 <= start < end <= len(text) or text[start:end] != evidence['quote']:
        raise ValueError('evidence span')


def component(evidence):
    for label, (role, sku) in REGISTRY.items():
        match = re.fullmatch(re.escape(label) + r'(?: ×([1-9][0-9]{0,2}))?(?: (б/у|новый))?', evidence['quote'])
        if match:
            count, condition = match.groups()
            return dict(role=role, sku=sku, quantity=int(count or 1),
                        condition={'б/у': 'used', 'новый': 'new', None: 'unknown'}[condition], evidence=evidence)


AMOUNT = r'[1-9][0-9]{0,7}'
ASK = re.compile(fr'цена (?:(от) )?({AMOUNT})(?:–({AMOUNT}))? ₽(?: (за штуку|за лот|за комплект))?'
                 r'(?: (доставка включена|доставка отдельно))?(?: (при самовывозе|при заказе от ([1-9][0-9]{0,2}) шт\.))?')
UNITS = {'за штуку': 'unit', 'за лот': 'lot', 'за комплект': 'bundle', None: 'unknown'}


def price(evidence):
    quote = evidence['quote']
    row = dict(kind='quote', low_kopeks=None, high_kopeks=None, unit='unknown', minimum_quantity=None,
               delivery='unknown', eligibility=None, evidence=evidence)
    if quote == 'цена по запросу':
        return row
    extra = re.fullmatch(fr'(аванс|доставка) ({AMOUNT}) ₽', quote)
    if extra:
        role, amount = extra.groups()
        kind = {'аванс': 'deposit', 'доставка': 'delivery'}[role]
        return row | dict(kind=kind, low_kopeks=int(amount) * 100, delivery='excluded' if kind == 'delivery' else 'unknown')
    match = ASK.fullmatch(quote)
    if match:
        lower, low, high, unit, shipping, eligibility, minimum = match.groups()
        if high is not None and (lower is not None or int(high) <= int(low)):
            raise ValueError('invalid range')
        delivery = {None: 'unknown', 'доставка включена': 'included', 'доставка отдельно': 'excluded'}[shipping]
        return row | dict(kind='range' if high else 'from' if lower else 'exact', low_kopeks=int(low) * 100,
                          high_kopeks=int(high) * 100 if high else None, unit=UNITS[unit], delivery=delivery,
                          eligibility=eligibility, minimum_quantity=int(minimum) if minimum else None)


def headline_price(headline):
    match = re.fullmatch(fr'({AMOUNT}) ₽', headline)
    if match:
        return dict(kind='headline', low_kopeks=int(match[1]) * 100, high_kopeks=None, unit='unknown',
                    minimum_quantity=None, delivery='unknown', eligibility=None,
                    evidence=span(headline, 0, headline, 'headline'))


def clauses(anchor):
    quote = anchor['quote']
    prefix = PREFIX.match(quote)
    cursor = prefix.end() if prefix else 0
    for token in quote[cursor:].split('; '):
        yield span(quote, anchor['start'] + cursor, token)
        cursor += len(token) + 2


def anchors(body):
    cursor = 0
    group = span(body, 0, CHOICE) if body.startswith(CHOICE + '\n') else None
    for line in body.split('\n'):
        if line and not (cursor == 0 and group):
            yield span(body, cursor, line), group
        cursor += len(line) + 1


def recognize(anchor, alternative):
    items, amounts = [], []
    for evidence in clauses(anchor):
        item = component(evidence)
        if item is not None:
            items.append(item)
            continue
        amount = price(evidence)
        if amount is None:
            raise ValueError('unsupported or ambiguous clause')
        amounts.append(amount)
    if not items or not amounts:
        raise ValueError('missing components or price semantics')
    return dict(anchor=anchor, alternative=alternative, components=items, prices=amounts)


def validate(body, result):
    check_shape(result, SCHEMA)
    expected = list(anchors(body))
    variants = result['variants']
    if not variants or len(variants) != len(expected):
        raise ValueError('incomplete variant coverage')
    labels = [PREFIX.match(anchor['quote']) for anchor, _ in expected]
    if expected[0][1] is not None:
        if len(labels) < 2 or not all(labels) or len({label[0] for label in labels}) != len(labels):
            raise ValueError('alternative group requires distinct variants')
    elif any(labels):
        raise ValueError('alternative group evidence missing')
    for variant, (anchor, alternative) in zip(variants, expected):
        validate_span(variant['anchor'], body, 'body')
        if variant['alternative'] is not None:
            validate_span(variant['alternative'], body, 'body')
        for facts in (variant['components'], variant['prices']):
            for fact in facts:
                validate_span(fact['evidence'], body, 'body')
        if variant != recognize(anchor, alternative):
            raise ValueError('evidence meaning, attachment or alternative group')
    return variants
