"""Bounded parsing of one student quantity, with an optional trailing unit."""

import math
import re

_UNITS = {
    "A": {"A": 1, "mA": .001, "kA": 1000, "μA": 1e-6, "µA": 1e-6,
          "amps": 1, "amp": 1, "amperes": 1, "安培": 1, "安": 1, "毫安": .001},
    "J": {"J": 1, "kJ": 1000, "MJ": 1e6, "Wh": 3600, "kWh": 3.6e6,
          "焦耳": 1, "千焦": 1000, "千瓦时": 3.6e6},
    "Ω": {"Ω": 1, "ohm": 1, "ohms": 1, "Ohm": 1, "Ohms": 1,
          "kΩ": 1000, "MΩ": 1e6, "欧姆": 1, "欧": 1},
    "s": {"s": 1, "min": 60, "h": 3600, "hr": 3600, "hours": 3600,
          "minutes": 60, "seconds": 1, "秒": 1, "分钟": 60, "小时": 3600},
    "EUR": {"EUR": 1, "€": 1, "euros": 1, "欧元": 1},
    "W": {"W": 1, "kW": 1000, "MW": 1e6, "mW": .001, "瓦": 1, "千瓦": 1000},
    "V": {"V": 1, "mV": .001, "kV": 1000, "伏": 1},
    "K": {"K": 1, "℃": 1, "°C": 1},  # Seed fields are temperature differences.
    "kg": {"kg": 1, "g": .001, "克": .001, "千克": 1},
    "%": {"%": 1, "％": 1},
}
_SCALE = {unit: (kind, scale) for kind, units in _UNITS.items()
          for unit, scale in units.items()}
_SUFFIX = re.compile("(" + "|".join(map(re.escape, _SCALE)) + r")$")
_PREFIX = re.compile(
    r"^(?:(?:(?:the|my)\s+)?(?:answer|result|current|fault current|resistance|power|energy|cost)"
    r"\s*(?:\bis\s+|[:：=]\s*)|(?:答案|结果|电流|故障电流|电阻|功率|能量|费用)\s*[是为：:=]\s*"
    r"|[a-zΔ][a-z_0-9]{0,24}\s*[=≈]\s*)", re.I,
)
_TOKEN = re.compile(r"\s*((?:[0-9]+(?:[.,][0-9]+)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|\*\*|[-+*/^()])")
_PRIORITY = {"+": 1, "-": 1, "*": 2, "/": 2, "^": 3, "**": 3}
_SUPER = "⁰¹²³⁴⁵⁶⁷⁸⁹"


def _calculate(source: str) -> float:
    tokens = []
    pos = 0
    while pos < len(source):
        match = _TOKEN.match(source, pos)
        if not match or len(tokens) >= 64:
            raise ValueError
        # A comma before three digits can also be a thousands separator.
        if re.fullmatch(r"[1-9][0-9]{0,2},[0-9]{3}(?:[eE][+-]?[0-9]+)?", match[1]):
            raise ValueError
        tokens.append(match[1].replace(",", "."))
        pos = match.end()
    tokens.reverse()

    def expression(minimum: int) -> float:
        token = tokens.pop()
        if token == "(":
            value = expression(1)
            if tokens.pop() != ")":
                raise ValueError
        elif token in ("+", "-"):
            value = expression(3) * (-1 if token == "-" else 1)
        else:
            value = float(token)
            if value == 0 and re.search("[1-9]", token.lower().split("e")[0]):
                raise ValueError
        if not math.isfinite(value):
            raise ValueError
        while tokens and _PRIORITY.get(tokens[-1], 0) >= minimum:
            op = tokens.pop()
            power = op in ("^", "**")
            right = expression(_PRIORITY[op] + (0 if power else 1))
            if power:
                if abs(right) > 100 or value == right == 0:
                    raise ValueError
                value = math.pow(value, right)
            elif op == "+":
                value += right
            elif op == "-":
                value -= right
            elif op == "*":
                value *= right
            else:
                value /= right
            if not math.isfinite(value):
                raise ValueError
        return value

    result = expression(1)
    if tokens:
        raise ValueError
    return result


def _quantity(part: str, expected: str) -> float:
    part = part.strip()
    # Custom units from other subjects have no implied conversions.
    if expected and expected not in _SCALE and part.endswith(expected):
        return _calculate(part[:-len(expected)].rstrip())
    suffix = _SUFFIX.search(part)
    scale = 1
    if suffix or part.startswith("€"):
        if suffix and part.startswith("€"):
            raise ValueError
        unit = suffix[1] if suffix else "€"
        part = part[:-len(unit)].rstrip() if suffix else part[1:].strip()
        kind, multiplier = _SCALE[unit]
        target, divisor = _SCALE[expected]
        if kind != target:
            raise ValueError
        scale = multiplier / divisor
    result = _calculate(part) * scale
    if not math.isfinite(result):
        raise ValueError
    return result


def parse_quantity(text: str, expected_unit: str) -> float | None:
    """Assume omitted units match the field. Require agreement across equalities."""
    if not isinstance(text, str) or len(text) > 256 or not isinstance(expected_unit, str):
        return None
    source = re.sub(r"[。.]$", "", text.strip()).strip()
    source = source.translate(str.maketrans("×·÷−（）＝", "**/-()="))
    source = _PREFIX.sub("", source)
    # Keyboard shortcuts are operators only between factors, never inside labels or units.
    source = re.sub(r"(?<=[0-9)])\s*[xXｘＸ]\s*(?=[0-9.(])", "*", source)
    digits = str.maketrans(_SUPER + "⁺⁻", "0123456789+-")
    source = re.sub(
        r"(?<=[0-9)])([⁺⁻]?[" + _SUPER + r"]+)(?![0-9])",
        lambda match: "^" + match[1].translate(digits),
        source,
    )
    try:
        values = [_quantity(part, expected_unit.strip()) for part in source.split("=")]
    except (ArithmeticError, ValueError, KeyError, IndexError):
        return None
    return values[-1] if all(math.isclose(v, values[-1]) for v in values) else None
