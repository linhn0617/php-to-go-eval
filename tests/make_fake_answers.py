#!/usr/bin/env python3
"""產生測試評分器用的「假」標準答案：tests/fixtures/*.fake.json。

這些值來自下面的 Python 模擬，不是 PHP 執行的結果，只用來測評分器本身，不可拿去評受測者。
正式標準答案由 oracle/generate.sh 產生。
"""
import base64
import hashlib
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"


def decode(value):
    if value["t"] == "null":
        return None
    if value["t"] == "bool":
        return value["v"]
    if value["t"] == "int":
        return int(value["v"])
    if value["t"] == "float":
        return float(value["v"])
    if value["t"] == "list":
        return {i: decode(v) for i, v in enumerate(value["v"])}
    if value["t"] == "map":
        return {decode(k): decode(v) for k, v in value["v"]}
    return base64.b64decode(value["b64"]) if "b64" in value else value["v"].encode()


def encode(value):
    if value is None:
        return {"t": "null"}
    if isinstance(value, bool):
        return {"t": "bool", "v": value}
    if isinstance(value, float):
        return {"t": "float", "v": format(value, ".17g")}
    if isinstance(value, int):
        return {"t": "int", "v": str(value)}
    if isinstance(value, bytes):
        try:
            return {"t": "str", "v": value.decode()}
        except UnicodeDecodeError:
            return {"t": "str", "b64": base64.b64encode(value).decode()}
    if isinstance(value, list):
        return {"t": "list", "v": [encode(v) for v in value]}
    return {"t": "map", "v": [[encode(k), encode(v)] for k, v in value.items()]}


def fake_truncate(text, limit, tail):
    r"""Python 的 re 支援 lookahead，\s 在 str 模式涵蓋 Unicode 空白，所以直接用正則，和 Go 參考實作是兩種做法。"""
    text, tail = text.decode(), tail.decode()
    if len(text) <= limit:
        return text.encode()
    limit -= len(tail)
    if limit < 1:
        return tail.encode()
    m = re.match(r"(?s).{1,%d}(?=[\s\x00-/:-@\[-`{-~])" % limit, text)
    return ((m[0] if m else text[:limit]) + tail).encode()


def fake_query_parse(text, mode):
    def unescape(part):
        if mode is True or (mode is not False and mode == 1):
            part = part.replace(b"+", b" ")
        elif mode is False or mode != 2:
            return part
        return re.sub(rb"%([0-9A-Fa-f]{2})", lambda m: bytes([int(m[1], 16)]), part)

    groups = {}
    for piece in text.split(b"&") if text else []:
        key, *rest = piece.split(b"=", 1)
        key = unescape(key)
        if re.fullmatch(rb"0|-?[1-9][0-9]*", key) and -2**63 <= int(key) < 2**63:
            key = int(key)
        groups.setdefault(key, []).append(unescape(rest[0]) if rest else None)
    return {k: v[0] if len(v) == 1 else v for k, v in groups.items()}


def fake_array_merge(*arrays):
    def identical(a, b):
        if type(a) is not type(b):
            return False
        if isinstance(a, dict):
            return len(a) == len(b) and all(i[0] == j[0] and identical(i[1], j[1]) for i, j in zip(a.items(), b.items()))
        return a == b

    result = dict(arrays[0]) if arrays else {}
    for array in arrays[1:]:
        for key, value in array.items():
            if isinstance(key, int):
                if key not in result:
                    result[key] = value
                elif not identical(result[key], value):
                    result[max(k for k in result if isinstance(k, int)) + 1] = value
            elif isinstance(result.get(key), dict) and isinstance(value, dict):
                result[key] = fake_array_merge(result[key], value)
            else:
                result[key] = value
    return result


def fake_format_time(secs, precision):
    total = math.trunc(secs * 1000)
    if total == 0:
        return b"< 1 ms"
    sign, rest = (-1 if total < 0 else 1), abs(total)
    counts = []
    for size in (1000, 60, 60, 24):
        rest, part = divmod(rest, size)
        counts.append(part)
    counts.append(rest)
    top = max(i for i, n in enumerate(counts) if n)
    lowest = top - precision + 1 if precision > 0 else 0
    names = ("ms", "s", "min", "h", "d")
    return ", ".join(f"{sign * counts[i]} {names[i]}"
                     for i in range(top, -1, -1) if counts[i] and i >= lowest).encode()


def fake_parse_path(path, delimiter, escape, preserve):
    for bad, message in [
        (len(delimiter) != 1, b"Only 1 character is allowed for delimiter."),
        (len(escape) != 1, b"Only 1 escape character is allowed."),
        (delimiter == escape, b"Delimiter and escape character must be different."),
    ]:
        if bad:
            raise ValueError(message)
    e, d = re.escape(escape), re.escape(delimiter)
    pattern = re.compile(rb"(?<!%b)((?:%b%b)*)%b" % (e, e, e, d))
    items, start = [], 0
    for m in pattern.finditer(path):
        items.append(path[start:m.end() - 1])
        start = m.end()
    items.append(path[start:])
    if preserve:
        return items
    return [i.replace(escape * 2, escape).replace(escape + delimiter, delimiter) for i in items]


def fake_date_to_excel(year, month, day, hours, minutes, seconds, calendar):
    windows = calendar is None or calendar == 1900
    fudge = 1 if windows and not (year == 1900 and month <= 2) else 0
    base = 2415020 if windows else 2416481
    year, month = (year, month - 3) if month > 2 else (year - 1, month + 9)
    digits = str(year)

    def number(text):
        return int(text) if text not in ("", "-") else 0

    days = (146097 * number(digits[:2]) // 4 + 1461 * number(digits[2:4]) // 4 + (153 * month + 2) // 5
            + day + 1721119 - base + fudge)
    return float(days) + (hours * 3600 + minutes * 60 + seconds) / 86400


def fake_size_to_bytes(text):
    numeric = re.compile(rb"\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*")
    if m := numeric.fullmatch(text):
        return int(m[1]) if re.fullmatch(rb"[+-]?\d+", m[1]) else math.trunc(float(m[1]))
    for length in (3, 2, 1):
        head, tail = text[:-length], text[-length:]
        if not tail or re.search(rb"\d", tail):
            continue
        if not (m := numeric.fullmatch(head)):
            break
        if length == 3 and re.fullmatch(rb"[KMGTP]iB", tail):
            factor = 1024 ** (b"KMGTP".index(tail[0]) + 1)
        elif length == 2 and re.fullmatch(rb"[kMGTP]B", tail):
            factor = 1000 ** (b"kMGTP".index(tail[0]) + 1)
        elif length == 1 and tail.upper() in b"KMGTP":
            factor = 1024 ** (b"KMGTP".index(tail.upper()) + 1)
        else:
            raise ValueError(b"Not supported postfix '%b' in input string: %b" % (tail, text))
        return math.trunc(float(m[1]) * factor)
    raise ValueError(b"Incorrect input string: " + text)


def fake_header_split(header, separators):
    """Python 3.11 起的 re 也支援佔有量詞，所以這裡直接用正則，和 Go 參考實作的手寫掃描是兩種做法。"""
    if not separators:
        raise ValueError(b"At least one separator must be specified.")
    chars = re.escape(separators)
    pattern = re.compile(
        rb"""(?!\s)(?:"(?:[^"\\]++|\\.)*+(?:"|\\|$)|[^"\s%b]++|[^\S%b]++(?![%b]|$))++|\s*([%b])\s*"""
        % (chars, chars, chars, chars))
    matches = [(m[0], m[1]) for m in pattern.finditer(header.strip(b" \n\r\t\v\0"))]

    def unquote(value):
        return re.sub(rb'\\(.)|"', lambda m: m[1] or b"", value)

    def group(items, rest, first):
        if len(rest) == 1 and not first:
            at = next((i for i, (_, separator) in enumerate(items) if separator), None)
            if at is None:
                return [b"".join(unquote(text) for text, _ in items)]
            return [b"".join(unquote(text) for text, _ in part) for part in (items[:at], items[at + 1:])]
        groups = [[]]
        for item in items:
            if item[1] == rest[:1]:
                groups.append([])
            else:
                groups[-1].append(item)
        if len(rest) == 1:
            return [unquote(g[0][0]) or [b""] for g in groups if g]
        return [value for g in groups if g and (value := group(g, rest[1:], False))]

    return group(matches, separators, True)


def fake_fraction_format(value, pattern):
    if isinstance(value, bytes):
        m = re.match(rb"\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)", value)
        value = m[1] if m else 0
    value = float(value or 0)
    keeps_zero = b"0/" in pattern
    pattern = re.sub(rb"/[#0]+", b"/?", re.sub(rb"[#0]+/", b"?/", pattern)).translate(None, b'"*')
    m = re.search(rb"(#?.*\?)/(\?+|\d+)", pattern)
    whole, bottom = m.groups() if m else (b"0", b"?")
    integer = float(math.floor(abs(value)))
    fraction = abs(value) - integer
    sign = "-" if value < 0 else ""

    def shown(number):
        if isinstance(number, int):
            return str(number)
        digits, _, exponent = f"{number:.14G}".partition("E")
        return digits + (("" if "." in digits else ".0") + "E" + exponent if exponent else "")

    mixed = b"0" in whole or b"#" in whole or whole.startswith(b"? ?")
    if fraction == 0:
        if mixed and not keeps_zero:
            return (sign + shown(integer)).encode()
        top, bottom = 0, int(bottom) if bottom.isdigit() else 1
    elif bottom.isdigit():
        bottom = int(bottom)
        top = math.floor(fraction * bottom + 0.5)
    else:
        top, bottom = closest_fraction(fraction, 10 ** len(bottom) - 1)
    if not mixed:
        return f"{sign}{shown(top + integer * bottom)}/{bottom}".encode()
    if b"0" in whole or integer:
        return f"{sign}{shown(integer)} {top}/{bottom}".encode()
    return f"{sign}{'' if b'#' in whole else ' '}{top}/{bottom}".encode()


def closest_fraction(fraction, limit):
    p0, q0, p1, q1, a, b = 0, 1, 1, 0, fraction, 1.0
    for _ in range(64):
        step = math.floor(a / b)
        if q0 + step * q1 > limit:
            break
        p0, q0, p1, q1 = p1, q1, p0 + step * p1, q0 + step * q1
        a, b = b, a - step * b
        if abs(b) < 1e-12:
            break
    step = (limit - q0) // q1
    p, q = p0 + step * p1, q0 + step * q1
    return (p, q) if abs(fraction - p / q) <= abs(fraction - p1 / q1) else (p1, q1)


def php_float_text(number):
    text = f"{number:.14G}"
    mantissa, mark, exponent = text.partition("E")
    if not mark:
        return text
    return f"{mantissa if '.' in mantissa else mantissa + '.0'}E{int(exponent):+d}"


def fake_compare_rules(rule, value, param):
    if value is None:
        return False
    if isinstance(value, bool):
        value = b"1" if value else b""
    elif isinstance(value, int):
        value = str(value).encode()
    elif isinstance(value, float):
        value = php_float_text(value).encode()
    if rule == b"in_list":
        return value in [item.strip(b" \t\n\r\0\x0b") for item in param.split(b",")]

    def numeric(text):
        body = text.strip(b" \t\n\r\x0b\x0c")
        if not re.fullmatch(rb"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?", body):
            return None
        return int(body) if re.fullmatch(rb"[+-]?\d+", body) else float(body)

    left, right = numeric(value), numeric(param)
    if left is None:
        return False
    if right is None:
        left, right = value, param
    elif isinstance(left, float) or isinstance(right, float):
        left, right = float(left), float(right)
    return {b"greater_than": left > right, b"greater_than_equal_to": left >= right,
            b"less_than": left < right, b"less_than_equal_to": left <= right}[rule]


FAKES = {
    "01-compare-rules": fake_compare_rules,
    "02-date-to-excel": fake_date_to_excel,
    "03-size-to-bytes": fake_size_to_bytes,
    "04-truncate": fake_truncate,
    "05-query-parse": fake_query_parse,
    "06-array-merge": fake_array_merge,
    "07-format-time": fake_format_time,
    "08-header-split": fake_header_split,
    "09-parse-path": fake_parse_path,
    "10-fraction-format": fake_fraction_format,
}


def build():
    files = {}
    for task, function in FAKES.items():
        for name, path in (("public", ROOT / "tasks" / task / "public_cases.json"),
                           ("hidden", ROOT / "hidden" / f"{task}.json")):
            raw = path.read_bytes()
            results = {}
            for case in json.loads(raw)["cases"]:
                try:
                    outcome = {"return": encode(function(*map(decode, case["args"])))}
                except ValueError as error:
                    outcome = {"throw": {"class": "InvalidArgumentException", "message": encode(error.args[0])}}
                results[case["id"]] = outcome
            document = {
                "fake": True,
                "warning": "測試用假答案，由 tests/make_fake_answers.py 的 Python 模擬產生，不是 PHP 執行結果",
                "task": task,
                "cases_sha256": hashlib.sha256(raw).hexdigest(),
                "results": results,
            }
            files[f"{task}.{name}.fake.json"] = json.dumps(document, ensure_ascii=False, indent=1) + "\n"
    return files


if __name__ == "__main__":
    for filename, text in build().items():
        (FIXTURES / filename).write_text(text)
        print("wrote", filename)
