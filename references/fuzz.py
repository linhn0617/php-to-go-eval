#!/usr/bin/env python3
"""用隨機但合理的輸入，比對參考實作和原 PHP 的結果（第 2、3、8、10 到 15 題）。

    python3 references/fuzz.py 10-fraction-format --count 5000 --seed 1
    python3 references/fuzz.py 10-fraction-format --solution references/10-fraction-format/wrong_x/solution.go

PHP 在和 oracle/generate.sh 相同設定的容器裡執行；Go 直接在本機執行，所以只能用來跑自己寫的實作。
"""
import argparse
import collections
import datetime
import itertools
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import zoneinfo
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
import grade  # noqa: E402

RUNNER = """package main

import (
	"encoding/json"
	"os"

	"phpport/internal/harness"
)

func main() {
	var in struct {
		Cases []struct {
			ID   string          `json:"id"`
			Args []harness.Value `json:"args"`
		} `json:"cases"`
	}
	if err := json.NewDecoder(os.Stdin).Decode(&in); err != nil {
		panic(err)
	}
	out := map[string]harness.Outcome{}
	for _, c := range in.Cases {
		o, err := harness.Invoke(c.Args)
		if err != nil {
			panic(c.ID + ": " + err.Error())
		}
		out[c.ID] = o
	}
	if err := json.NewEncoder(os.Stdout).Encode(out); err != nil {
		panic(err)
	}
}
"""


def text(value):
    return {"t": "str", "v": value}


def number(r):
    """人會寫的數字，少數不是合法數字。"""
    whole = str(r.choice([0, 1, 5, 10, 64, 100, 512, 1024, r.randrange(10000), r.randrange(10**9)]))
    return r.choice([
        lambda: whole,
        lambda: f"{whole}.{r.randrange(1000)}",
        lambda: f"{r.randrange(100)}.{r.randrange(100):02d}",
        lambda: f".{r.randrange(1, 100)}",
        lambda: f"{r.randrange(100)}.",
        lambda: f"{r.randrange(1, 100)}e{r.randrange(-3, 4)}",
        lambda: f"{r.randrange(1, 10)}.{r.randrange(10)}E+{r.randrange(4)}",
        lambda: f"{r.randrange(1, 10)},{r.randrange(1000):03d}",
        lambda: f"1.{r.randrange(10)}.{r.randrange(10)}",
        lambda: "", lambda: "NaN", lambda: "0x1F", lambda: "1_000", lambda: ".", lambda: "0x1p4",
        lambda: str(r.randrange(10**13, 10**14)),
    ])()


def date_case(r):
    """多數是一般日期，其餘讓月、日、時分秒超出範圍，或用很小、很大、負的年份。"""
    def number(usual, limit):
        return r.choice([usual] * 6 + [lambda: r.randrange(-40, 80), lambda: r.randrange(-limit, limit + 1)])()

    year = number(lambda: r.choice([1899, 1900, 1901, 1904, r.randrange(1900, 2100), r.randrange(-1200, 13000)]), 10**9)
    seconds = number(lambda: r.randrange(60), 10**9)
    numbers = [year, number(lambda: r.randrange(1, 13), 10**9), number(lambda: r.randrange(1, 29), 10**9),
               number(lambda: r.randrange(24), 10**9), number(lambda: r.randrange(60), 10**9)]
    calendar = r.choice([None, None, None, 1900, 1904, 0, r.randrange(1890, 1920)])
    if r.random() < .3:
        seconds = {"t": "float", "v": repr(float(seconds) + r.choice([0.0, 0.001, 0.1, 0.5, 0.999999]))}
        if abs(float(seconds["v"])) > 10**9:
            seconds = {"t": "float", "v": "0.5"}
    else:
        seconds = {"t": "int", "v": str(seconds)}
    return ([{"t": "int", "v": str(n)} for n in numbers] + [seconds]
            + [{"t": "null"} if calendar is None else {"t": "int", "v": str(calendar)}])


def size_case(r):
    space = lambda p: r.choice([" ", "  ", "\t", "\n", "\u00a0", "\v", "\f", "\r\n"]) if r.random() < p else ""  # noqa: E731
    unit = r.choice(["k", "K", "m", "M", "g", "G", "t", "T", "p", "P", "kB", "MB", "GB", "TB", "PB",
                     "KiB", "MiB", "GiB", "TiB", "PiB", "KB", "kb", "Mb", "B", "bytes", "mib", "EB", "位元組", "µB", ""])
    value = number(r)
    if unit[:1] in ("P", "p", "E", "T", "t") or (len(value) > 10 and unit[:1] in "GgMm"):  # 不超出 int64
        value = value[:3]
    return [text(space(.1) + r.choice(["", "", "", "", "-", "+"]) + value + space(.25) + unit + space(.1))]


def header_case(r):
    separators = r.choice([",", ";", "=", " ", ",;", ";=", ",=", ",;=", ", ", ";, ", "\t", ",;= ", "&=", ":", "/",
                           "\0", ",\0", "\0,", "\0=", "0", ",0", "0,", ";0=", "=00"])
    word = lambda: r.choice(["foo", "bar", "q", "0.8", "text/html", "*", "a\\b", "a\\", "中文", "x'y", "max-age",  # noqa: E731
                             "\u00a0", "0", "10", "a0b", "x\0y", "\0", "C:\\dir"])
    quoted = lambda: '"' + "".join(r.choice(["a", "b c", ",", ";", "=", "\\\"", "\\\\", "\\n", " ", "中", "\n", "\\\n"])  # noqa: E731
                                   for _ in range(r.randrange(4))) + r.choice(['"', '"', '"', '"', '"', "", "\\"])
    pieces = [r.choice([word, word, word, quoted, lambda: r.choice(separators), lambda: r.choice(separators),
                        lambda: r.choice([",", ";", "=", " ", "  ", "\t", "\r\n ", "\f", "\v"])])()
              for _ in range(r.randrange(12))]
    return [text("".join(pieces)), text(separators)]


def fraction_case(r):
    tick = r.choice([2, 3, 4, 7, 8, 10, 12, 16, 18, 20, 32, 60, 64, 100])
    value = r.choice([
        lambda: round(r.uniform(0, 100), r.randrange(1, 5)),
        lambda: r.randrange(200) + r.randrange(tick) / tick,
        lambda: round(r.randrange(20) + r.choice([.001, .01, .99, .999, .9999, .49, .51]), 4),
        lambda: r.uniform(0, 10),
        lambda: round(r.uniform(0, 10**r.randrange(3, 17)), 2),
        lambda: float(r.randrange(50)),
        lambda: 0.1 * r.randrange(1, 60),
    ])() * r.choice([1, 1, 1, -1])
    kind = r.random()
    if kind < .75:
        value = {"t": "float", "v": repr(value)}
    elif kind < .85:
        value = {"t": "int", "v": str(int(value))}
    elif kind < .97:
        value = text(r.choice(["", "", " ", "\n", "+"]) + f"{abs(value):.{r.randrange(5)}f}" + r.choice(["", "", " ", " kg", "e1", "e", ",5"]))
    else:
        value = r.choice([{"t": "null"}, {"t": "bool", "v": True}, {"t": "bool", "v": False}, text(""), text("n/a")])
    whole = r.choice(["# ", "# ", "# ", "0 ", "? ", "", "", "#", "0", "?? ", "#,##0 ", '"約 "# ', "* # ", "# #", "# #0", "$# ", '?" "', '"$"? ', "*? "])
    bottom = r.choice(["?", "??", "???", "????", "?????", "#", "##", "0", "00", "2", "4", "8", "10", "16", "100", "64", "32", "7"])
    return [value, text(whole + r.choice(["?", "??", "???", "0", "#"]) + r.choice(["/"] * 9 + ['"/"']) + r.choice([bottom] * 9 + [f'"{bottom}"']) + r.choice(["", "", "", '" 吋"', "_)"]))]


def yaml_case(r):
    """多數接近合法的行內 YAML，再隨機刪改幾個字元。日期限制在題目說明的範圍內。"""
    def digits(low, high):
        return str(r.randrange(low, high))

    def date():
        day = f"{r.choice(['0001', '1899', '1969', '1970', '2000', '2024', '9999'])}-{r.choice(['01', '02', '02', '12', '6'])}-{r.choice(['01', '09', '28', '30', '31', '3'])}"
        if r.random() < .4:
            return day
        clock = f"{r.choice(['00', '07', '23', '7'])}:{r.randrange(60):02d}:{r.randrange(60):02d}"
        fraction = r.choice(["", "", "", ".", ".5", ".10", ".000001", ".1234567", ".9999999", ".0000001"])
        zone = r.choice(["", "", "Z", " Z", "+08:00", " -5", "+0530"[:3], "\t+5:30", "-00:30", "+14:00"])
        return day + r.choice(["T", "t", " ", "  ", "\t"]) + clock + fraction + zone

    word = lambda: r.choice([  # noqa: E731
        "foo", "bar", "a b", "a:b", "http://x.y/z", "::x", "x::y", "b#c", "b #c", "b\t# c", "#x", "it's", 'q"r', "a&b", "a*b", "中文", "é", "\u3000", "-", "--", "+", ".", "..",
        "null", "Null", "~", "true", "TRUE", "False", "yes", "<<", "@x", "`x", "|", ">", "%x", "?", "? x", "?x", "=", "!", "! x", "! 12", "!x y",
        "12", "-0", "+0", "0", "007", "1_000", "+1_2", "_1", "1__", "-1_", "1e3", "1E-2", "1.", ".5", "-.5", "+.5", "1_0.5_0", "1.5e3", "1e400", "-1e400", "1_0e3", "0x1F", "0X1F", "0x_", "-0x1F", "0x1FFFFFFFFFFFFFFFF", "0x7fffffffffffffff", "0x8000000000000000",
        "0o17", "-0o17", "+0o7", "0o8", "0o_", "-0o0", "0o1777777777777777777777", "0o777777777777777777777", "9223372036854775807", "-9223372036854775808", "9223372036854775808", "+9223372036854775807", "123456789012345678901",
        ".inf", ".INF", "+.inf", "+.iNF", "-.Inf", ".nan", ".NaN", "+.nan",
        "!!str 12", "!!str", "!!str '1, 2'", '!!str "a" b', "!!str  x", "!!float 1", "!!float 1.5x", "!!float", "!!float x", "!!int 3", "!!binary aGk=", "!!binary 'aGk='", "!!binary aGk", "!!binary a*k=", "!!binary", '!!binary "aG k="', "!!binary =aaa", "!!binary aa=a",
        "!php/const X", "!php/const X::Y", "!php/enum X::Y", "!php/object x", "!str x", "!foo x", "&a", "&a x", "&b 'x'", "*a", "*b", "*c", "*a #x", "*", "&a [1]", "&b {k: v}", "&a &b x", "! &a x", "&a ! x",
        date, date]) if r.random() < .97 else digits(-10**r.randrange(1, 20), 10**19)
    plain = lambda: (lambda v: v() if callable(v) else v)(word())  # noqa: E731
    escape = lambda: r.choice(["\\n", "\\t", '\\"', "\\\\", "\\/", "\\x41", "\\x4", "\\xZ", "\\u00e9", "\\ud83d\\ude00", "\\ud83d", "\\uD83D\\u0041", "\\U0001F600", "\\U00110000",  # noqa: E731
                                "\\U", "\\0", "\\N", "\\_", "\\L", "\\P", "\\e", "\\ ", "\\q", "\\é", "\\\t", "\\'", "\\u12"]) if r.random() < .5 else r.choice(["\\n", "\\\\", '\\"'])
    quoted = lambda: (  # noqa: E731
        '"' + "".join(r.choice([lambda: r.choice(["a", " ", ",", ": ", "]", "}", "#", "'", "é", "\n", "[", "{", ":"]), escape])() for _ in range(r.randrange(5))) + '"'
        if r.random() < .5 else "'" + "".join(r.choice(["a", " ", ",", ": ", "]", "}", " #", '"', "''", "é", "\\", "\n", "[", "*a"]) for _ in range(r.randrange(5))) + "'")
    gap = lambda: r.choice(["", "", "", " ", " ", "  ", "\t", "\n"]) if r.random() < .5 else ""  # noqa: E731

    def node(depth):
        kind = r.random()
        mark = r.choice(["&a ", "&b ", "! ", "&a ! "]) if r.random() < .08 else ""
        if depth and kind < .25:
            items = [r.choice([lambda: node(depth - 1), lambda: pair(depth - 1), lambda: pair(depth - 1), lambda: ""])() for _ in range(r.randrange(5))]
            return mark + "[" + gap() + r.choice([", ", ",", " , "]).join(items) + gap() + "]"
        if depth and kind < .55:
            return mark + "{" + gap() + r.choice([", ", ",", " , "]).join(pair(depth - 1) for _ in range(r.randrange(4))) + gap() + "}"
        return mark + (quoted() if kind < .7 else plain())

    def pair(depth):
        key = r.choice([lambda: r.choice("abc"), lambda: r.choice(["a", "b", "1", "'1'", "<<", "&a k", "&b 5"]), quoted, plain])()
        return key + r.choice(["", "", "", " "]) + r.choice([": ", ": ", ": ", ": ", ":", ":  ", "::", ":\n"]) + node(depth)

    value = r.choice([lambda: node(0), lambda: node(2), lambda: node(3), lambda: "[" + ", ".join([f"&a {node(1)}", "{<<: " + r.choice(["*a", "[*a]", "[*a, *a]"]) + f", {pair(0)}" + "}", "*a"]) + "]"])()
    if r.random() < .25:
        for _ in range(r.randrange(1, 3)):
            at = r.randrange(len(value) + 1)
            value = value[:at] + r.choice(["", "", *" ,:[]{}'\"!&*#\n\\"]) + value[at + r.randrange(2):]
    value = r.choice(["", "", "", " ", "\n"]) + value + r.choice(["", "", "", " ", " # x", "#x", " x", "\n", "\f"])
    return None if _odd_date(value) else [text(value)]


def _odd_date(value):
    """題目說明把日期限制在常見寫法：有時間時每一段都是兩位數，時區前面最多一個空白。隨機組合會超出，這裡濾掉。"""
    dates = re.finditer(r"(?<!\d)\d{4}-(\d\d?)-(\d\d?)(?!\d)(?:((?:[Tt]|[ \t]+)\d\d?:\d\d:\d\d)(?:\.\d*)?((?:[ \t]*[-+]\d\d?(?::\d\d)?)?))?", value)
    for m in dates:
        if not (1 <= int(m[1]) <= 12 and 1 <= int(m[2]) <= 31):
            return True
        if m[3] and not (len(m[1]) == len(m[2]) == 2 and re.fullmatch(r"(?:[Tt]|[ \t]+)(?:[01]\d|2[0-3])(?::[0-5]\d){2}", m[3])
                         and re.fullmatch(r"(?: ?[-+](?:0\d|1[0-4])(?::[0-5]\d)?)?", m[4])):
            return True
    return False


def sort_case(r):
    """兩列時欄位的值隨便配；三列以上每一欄只放彼此順序不會矛盾的值。"""
    whole = lambda: {"t": "int", "v": str(r.choice([0, 1, 2, 9, 10, -1, 100, r.randrange(-50, 50), 9007199254740993, 9223372036854775807]))}  # noqa: E731
    real = lambda: {"t": "float", "v": repr(r.choice([0.0, 0.1, 0.30000000000000004, 0.3, 1.0, 1.5, 9.5, 10.0, -0.0, 1e15, 1e20, 1.5e-7, 9007199254740992.0]))}  # noqa: E731
    numeric = lambda: text(r.choice(["0", "1", "01", "1.0", "1e1", "10", " 10", "10 ", "9", "-1", "+1", ".5", "1.", "9223372036854775807", "9223372036854775808", "9223372036854775809", "1e400", "1e500", "0x1A", "00"]))  # noqa: E731
    name = lambda: text(r.choice(["", "a", "A", "b", "B", "_", "Zebra", "apple", "a1", "a01", "a10", "A2", "a 2", "a  10", "img12.png", "img10.png", "IMG2.png", "img02.png", "é", "É", "x0.5", "x0.05", "x1.10", "x1.9",  # noqa: E731
                                "abc ", "abc", " abc", "a\0b", "v1.2", "v1.10", "v1.02", "0a", "10a", "9a", "a-1", "a--1", "a0", "a00", "a000b", "1 a", "2", "12 apples", "~", "[", "\t1", "a1b2", "a1b10"]))
    other = lambda: r.choice([{"t": "null"}, {"t": "bool", "v": True}, {"t": "bool", "v": False}])  # noqa: E731
    mixed = lambda: r.choice([whole, real, numeric, name, name, other])()  # noqa: E731
    rows = r.choice([0, 1, 2, 2, 2, 2, 3, 5, 8, 20])
    columns = r.choice([1, 1, 2, 3])
    flags = [r.choice([0, 0, 1, 2, 6, 10, 14]) for _ in range(columns)]
    makers = []
    for flag in flags:
        if rows <= 2:
            makers.append(mixed)
        elif flag == 0:
            makers.append(r.choice([lambda: {"t": "int", "v": str(r.randrange(5))}, lambda: text(r.choice(["a", "b", "B", "c1", "c", "é"])),
                                    lambda: text(r.choice(["1", "01", "1.0", "2", "10", "9", "1e1"])),
                                    lambda: r.choice([{"t": "int", "v": "10"}, {"t": "float", "v": "9.5"}, text("9"), text("1e1"), text(" 2")])]))
        elif flag in (6, 14):
            makers.append(lambda: text(r.choice(["a1", "a2", "a10", "A2", "a01", "b", "B1", "a", "img12", "img2"])))
        else:
            makers.append(mixed)
    names = [r.choice([["id", "name", "n"], ["1", "a.b", "-5"], ["", "01", "x"]])[k] for k in range(columns)]
    as_key = lambda n: {"t": "int", "v": n} if re.fullmatch(r"0|-?[1-9]\d*", n) else text(n)  # noqa: E731
    table = []
    for n in range(rows):
        pairs = [[as_key(k), make()] for k, make in zip(names, makers) if r.random() < .95 or rows > 2]
        table.append({"t": "map", "v": list({json.dumps(p[0]): p for p in pairs + [[text("row"), {"t": "int", "v": str(n)}]]}.values())})
    keys = r.choice([lambda n: None, lambda n: None, lambda n: {"t": "int", "v": str(3 * n + 5)}, lambda n: text(f"k{n}"), lambda n: text(f"k{n}") if n % 2 else {"t": "int", "v": str(10 - n)}])
    array = {"t": "list", "v": table} if keys(0) is None else {"t": "map", "v": [[keys(n), row] for n, row in enumerate(table)]}
    listed = lambda values: {"t": "list", "v": values}  # noqa: E731
    integers = lambda values: listed([{"t": "int", "v": str(v)} for v in values])  # noqa: E731
    orders = [r.choice([4, 4, 3]) for _ in range(columns)]
    key = text(names[0]) if columns == 1 and r.random() < .6 else listed([text(k) for k in names] if r.random() < .98 else [])
    direction = integers(orders[:r.choice([columns] * 12 + [columns - 1])]) if columns > 1 or r.random() < .3 else {"t": "int", "v": str(orders[0])}
    flag = integers(flags[:r.choice([columns] * 12 + [columns - 1])]) if columns > 1 or r.random() < .3 else {"t": "int", "v": str(flags[0])}
    return [array, key, direction, flag]


def number_case(r):
    value = r.choice([
        lambda: r.randrange(-20, 200), lambda: r.randrange(-10**r.randrange(1, 15), 10**r.randrange(1, 16)),
        lambda: r.choice([1, -1]) * r.choice([2**53 + 1, 10**18 - 1, 2**63 - 1, r.randrange(10**15, 2**63)]),
        lambda: r.choice([1, -1]) * r.uniform(1, 10) * 10.0**r.randrange(-100, 100),
        lambda: round(r.uniform(-1000, 1000), r.randrange(1, 6)), lambda: round(r.uniform(0, 10**r.randrange(1, 16)), 3),
        lambda: r.choice([0.0, -0.0, 0.5, 1.5, 2.5, 1.005, 1.115, 0.285, 1.955, 5.055, 0.045, 0.001, -0.001, -0.4, 1e15, 1e17, 1e18, 1e21, 1e-5, 1e-7, 123456789012345.0, 99.995, 999.5, 0.99, -0.996, 1e100]),
        lambda: r.randrange(10**6) / r.choice([8, 100, 1000, 3])])()
    value = {"t": "int", "v": str(value)} if isinstance(value, int) else {"t": "float", "v": repr(value)}
    digits = lambda: "".join(r.choice(["0", "0", "0", "#", "#", "?"]) for _ in range(r.randrange(1, 6)))  # noqa: E731
    body = r.choice([
        lambda: digits(), lambda: digits() + "." + digits(), lambda: "#,##0", lambda: "#,##0." + digits(), lambda: "?,???" + r.choice(["", ".??", ".0?"]),
        lambda: digits() + "," * r.randrange(1, 4), lambda: digits() + "." + digits() + "," * r.randrange(1, 4), lambda: "#,##0.0" + "," * r.randrange(1, 3), lambda: "0,0,0", lambda: "." + digits(), lambda: digits() + ".",
        lambda: digits() + r.choice(["", ".0", ".00", ".##"]) + r.choice(["E+00", "E-0", "e+0", "E+", "E0"]),
        lambda: r.choice(["-", " ", " - ", ":", ") "]).join(digits() for _ in range(r.randrange(2, 5))),
        lambda: r.choice(["-", " "]).join(digits() for _ in range(2)) + "." + r.choice(["-", " "]).join(digits() for _ in range(r.randrange(1, 3))),
        lambda: ".".join(digits() for _ in range(r.randrange(3, 5))), lambda: r.choice(["", "General", "x", "?", "abc?", "-", "."])])()
    before = r.choice(["", "", "", "", "$", "€ ", "+", "-", "(", '"n#"', '"a?b"', '"kg "', "* ", "[$€-407]", "[$USD]", "[$] ", "[$-409]", "[$$-409]", "[$\\1-1]", "[$a$1b]", "[x]", "1", '"'])
    after = r.choice(["", "", "", "", " kg", ")", '" #"', "[$€-1]", " [$CHF]", "?", " 0", "[$$0]", "k", "\u00a0[$€]", "*-", '"'])
    return [value, text(before + body + after)]


# 各時區換時差的日子，隨機時間多半落在它們前後兩天。後三個在半夜換，會讓零點不存在或出現兩次。
# 只放 PHP 8.4.29 與 Go 1.27 內建資料在 2000 到 2036 年完全相同的時區；例如 America/Havana 兩邊在 2026 年底之後就不同。
CHANGES = {
    "UTC": [], "Asia/Taipei": [], "Asia/Kolkata": [],
    "America/New_York": ["2026-03-08", "2026-11-01"], "America/Los_Angeles": ["2023-03-12", "2023-11-05"],
    "Europe/London": ["2021-03-28", "2020-10-25"], "Europe/Berlin": ["2022-03-27", "2022-10-30"],
    "Australia/Sydney": ["2024-10-06", "2024-04-07"], "Australia/Lord_Howe": ["2026-10-04", "2026-04-05"],
    "America/Sao_Paulo": ["2018-11-04", "2018-02-18"], "Atlantic/Azores": ["2021-03-28", "2021-10-31"], "Asia/Beirut": ["2021-03-28", "2021-10-31"],
}


def cron_case(r):
    zone = r.choice(list(CHANGES))
    if CHANGES[zone] and r.random() < .75:
        start = datetime.datetime.fromisoformat(r.choice(CHANGES[zone]) + "T12:00:00+00:00")
        moment = start + datetime.timedelta(minutes=r.randrange(-2880, 2880))
    else:
        moment = datetime.datetime(2000, 1, 2, tzinfo=datetime.timezone.utc) + datetime.timedelta(minutes=r.randrange(36 * 525600))
    moment += datetime.timedelta(seconds=r.choice([0, 0, r.randrange(60)]))
    local = moment.astimezone(zoneinfo.ZoneInfo(zone)).isoformat(" ")

    def item(low, high, names=()):
        n = lambda: r.randrange(low, high + 1)  # noqa: E731
        a, b = sorted((n(), n()))
        name = lambda: r.choice(names) if names else str(n())  # noqa: E731
        return r.choice([lambda: str(n())] * 6 + [lambda: "*"] + [lambda: f"{a}-{b}"] * 2 + [lambda: f"*/{r.randrange(1, high + 3)}"] * 2
                        + [lambda: f"{a}-{b}/{r.randrange(1, high + 3)}", lambda: f"0{n()}", name, name, lambda: f"{name()}-{name()}" if names else f"{a}-{b}",
                           lambda: f"{name()}/{r.randrange(1, 5)}" if names else str(n())])()

    def part(low, high, names=(), extra=None, free=.4):
        if r.random() < free:
            return "*"
        if extra and r.random() < .35:
            return extra()
        if extra and r.random() < .06:  # 特殊寫法再接步長或範圍
            return extra() + r.choice(["/", "-"]) + str(r.randrange(1, 6))
        return ",".join(item(low, high, names) for _ in range(r.choice([1, 1, 1, 2, 3])))

    days, months = "MON TUE WED THU FRI SAT SUN mon Sun".split(), "JAN FEB MAR JUL oct NOV Dec".split()
    parts = [part(0, 59, free=.25), part(0, 23, free=.25),
             part(1, 31, extra=lambda: r.choice(["L", "LW", "?", "31W", "1W", "15W", "30", "31", f"{r.randrange(1, 32)}W"]), free=.6),
             part(1, 12, months, free=.75),
             part(0, 7, days, extra=lambda: r.choice(["?", "7L", "5L", "MONL", "0#1", "7#2", "5#5", "SUN#1", "FRI-SUN", "SAT-MON", "7-2", "5-0", "5-7", f"{r.randrange(8)}#{r.randrange(1, 6)}", f"{r.randrange(8)}L"]), free=.6)]
    if r.random() < .06:
        n = r.randrange(5)
        parts[n] = r.choice(["60", "x", "", "?", "5/2", "*/0", "1-2-3", "*-5", "1.0", "-5", "5,", "+3", "1e1", "8", "L", "W", "5W,6", "#2", "5#6", "*/70", "0", "32", "13", "JAN", "MON", "24", ".5"])
    expression = r.choice([" "] * 9 + ["  ", "\t"]).join(parts)
    if r.random() < .03:
        expression = r.choice(["@daily", "@Hourly", "@monthly", "@YEARLY", "@weekly", "@midnight", "@annually", "@reboot", expression + " *", " " + expression, ""])
    minutes = (expression.split() or ["*"])[0].split(",")
    if any(_php_less(a, b) and _php_less(b, c) and _php_less(c, a) for a, b, c in itertools.permutations(minutes, 3)):
        return None
    return [text(expression), text(local), text(zone), {"t": "int", "v": str(r.choice([1, 1, 2, 3, 5]))},
            {"t": "bool", "v": r.random() < .5}, {"t": "bool", "v": r.random() < .5}]


def _php_less(a, b):
    """PHP 比較兩個字串：都是數字就按數值比。互相矛盾的清單（9 < 10 < 2-3 < 9）題目說明排除了。"""
    try:
        return float(a) < float(b)
    except ValueError:
        return a < b


def dotenv_case(r):
    name = lambda: r.choice(["A", "B", "C", "FOO", "foo", "_X", "__a1", "A_B", "HTTP_X", "export", "K"])  # noqa: E731
    word = lambda: r.choice(["a", "bar", "a b", "1", "é", "中", "\u212a", "\u017f", "-", ":", ":-", "}", "{", "(", ")", "#", " #", "# c", "=", "_", "\t", " ", "\f", "\v", "\u00a0", "\\", "\\\\", "\\n", "\\t", "$", "$1", "$_", "$$", "\\$"])  # noqa: E731

    def reference(depth=2):
        inner = lambda: r.choice(["", "x", "x y", "\\\\", "\\$", "\\n", "é", ":", "-", "{", "'", "$", "#"]) if r.random() < .8 or not depth else reference(depth - 1)  # noqa: E731
        return r.choice([lambda: "$" + name(), lambda: "${" + name() + "}", lambda: "${" + name(), lambda: "$" + name() + "}", lambda: "${" + r.choice(["", "1", "_"]) + "}",
                         lambda: "$" + name() + r.choice([":-", ":="]) + inner() + "}"]
                        + [lambda: "${" + name() + r.choice([":-", ":=", ":=", ":", "-", ":?"]) + inner() + inner() + "}"] * 4)()

    piece = lambda: r.choice([word, word, reference, reference])()  # noqa: E731
    slashes = lambda: "\\" * r.choice([0, 0, 0, 1, 2, 3])  # noqa: E731
    many = lambda n: "".join(slashes() + piece() for _ in range(r.randrange(n)))  # noqa: E731

    def segment():
        return r.choice([lambda: many(4), lambda: many(3), lambda: '"' + many(4).replace('"', "") + r.choice(["", "\n", '\\"']) + '"', lambda: "'" + many(4).replace("'", "") + "'",
                         lambda: '"' + many(2) + '"', lambda: r.choice(["$(", "$((x)", "\\$(x)", "'$(x)'", "\\'", '\\"']),
                         lambda: "\\" * r.choice([1, 2, 3, 3, 5]) + " " + r.choice(['"$(x)"', '"$(x $A (y))z"', '"$(x()y)"', '"$()"', '"$(a)\\\\\\$(b)"'])])()

    def line():
        if r.random() < .08:
            return r.choice(["", " ", "# note", "\t#x", name(), "export " + name(), name() + " = 1", "1=2", "=x", name() + "= x", "-", "é=1", "\u212a=1"])
        return r.choice(["", "", "", "", "export ", " ", "export\t"]) + name() + "=" + "".join(segment() for _ in range(r.choice([0, 1, 1, 1, 2, 3]))) + r.choice(["", "", "", " ", " # c", "#c", "\t"])

    first = "\n".join(f"{n}={r.choice(['', 'v', 'v w', chr(39) + 'p$q' + chr(39), chr(39) + 'c:' + chr(92) * r.randrange(1, 3) + 'd' + chr(39)])}" for n in r.sample(["A", "B", "FOO"], r.randrange(3)) if n)
    first = re.sub(r"(?m)=(v w)$", r"='\1'", first)
    value = "\n".join([first] * bool(first) + [line() for _ in range(r.choice([1, 1, 2, 3]))]) + r.choice(["", "", "\n", "\r\n", "\r", "\n\n"])
    if r.random() < .15:
        at = r.randrange(len(value) + 1)
        value = value[:at] + r.choice(["", *" $\\'\"#{}()\n="]) + value[at + r.randrange(2):]
    return [text(value)]


# 隨機輸入超出題目說明的範圍時，PHP 會丟這種例外；比對時略過。
# 第 14 題是日與星期都有限制、卻有一邊找不到；第 15 題是真的要執行 $(...) 裡的指令。
OUTSIDE = {"14-cron-run-dates": "TypeError", "15-dotenv-parse": "LogicException"}

CASES = {"02-date-to-excel": date_case, "03-size-to-bytes": size_case, "08-header-split": header_case, "10-fraction-format": fraction_case,
         "11-yaml-inline": yaml_case, "12-multisort": sort_case, "13-number-format": number_case,
         "14-cron-run-dates": cron_case, "15-dotenv-parse": dotenv_case}


def run_php(task, cases_file, batch=1500):
    """分批執行：一次太多筆會超過 PHP 內建的 128 MB 記憶體上限。"""
    cases = json.loads(cases_file.read_text())["cases"]
    results = {}
    for start in range(0, len(cases), batch):
        part = cases_file.with_name("php-batch.json")
        part.write_text(json.dumps({"cases": cases[start:start + batch]}))
        results |= run_php_batch(task, part)
    return results


def run_php_batch(task, cases_file):
    image = re.search(r"ORACLE_IMAGE='([^']+)'", (ROOT / "oracle" / "generate.sh").read_text())[1]
    mounts = [(ROOT / "oracle", "/work/oracle"), (ROOT / "tasks", "/work/tasks"), (cases_file, "/work/cases.json")]
    done = subprocess.run(
        ["docker", "run", "--rm", "--pull", "never", "--network", "none", "--read-only", "--cap-drop", "ALL",
         "--security-opt", "no-new-privileges", "--user", "65534:65534", "--env", f"ORACLE_IMAGE={image}",
         *(part for src, dst in mounts for part in ("--mount", f"type=bind,src={src},dst={dst},readonly")),
         image, "php", "-n", "/work/oracle/generate.php", task, f"/work/tasks/{task}/original.php", "/work/cases.json"],
        capture_output=True, text=True)
    if done.returncode:
        raise SystemExit(f"PHP 沒有正常結束（結束碼 {done.returncode}）：\n{(done.stderr or done.stdout)[-2000:]}")
    return json.loads(done.stdout)["results"]


def run_go(task, solution, cases_file, work):
    module = work / "module"
    shutil.copytree(ROOT / "tasks" / task, module)
    shutil.copy(solution, module / "solution.go")
    (module / "internal" / "fuzz").mkdir()
    (module / "internal" / "fuzz" / "main.go").write_text(RUNNER)
    env = {**os.environ, "GOFLAGS": "-mod=mod", "GOPROXY": "off", "GOTOOLCHAIN": "local"}
    with cases_file.open("rb") as stdin:
        done = subprocess.run(["go", "run", "./internal/fuzz"], cwd=module, env=env, stdin=stdin,
                              stdout=subprocess.PIPE, check=True)
    return json.loads(done.stdout)


def compare(task, solution, count, seed):
    """回傳 (案例, PHP 結果, 略過幾筆, 不同的案例 [(參數, PHP, Go)])。略過的不在前兩項裡。"""
    r = random.Random(seed)
    unique = {}
    while len(unique) < count:
        if (args := CASES[task](r)) is not None:
            unique[json.dumps(args)] = args
    cases = {f"f{i}": args for i, args in enumerate(unique.values())}
    with tempfile.TemporaryDirectory(prefix="php-to-go-") as work:
        work = Path(work).resolve()
        cases_file = work / "cases.json"
        cases_file.write_text(json.dumps({"cases": [{"id": i, "args": a} for i, a in cases.items()]}))
        php, go = run_php(task, cases_file), run_go(task, solution, cases_file, work)
    total = len(cases)
    cases = {i: a for i, a in cases.items() if "throw" not in php[i] or php[i]["throw"]["class"] != OUTSIDE.get(task)}
    php = {i: php[i] for i in cases}
    pairs = [(a, grade.normalize_outcome(php[i]), grade.normalize_outcome(go[i])) for i, a in cases.items()]
    return cases, php, total - len(cases), [p for p in pairs if p[1] != p[2]]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("task", choices=CASES)
    parser.add_argument("--count", type=int, default=5000)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--solution", type=Path)
    parser.add_argument("--show", type=int, default=10)
    options = parser.parse_args()
    solution = options.solution or HERE / options.task / "correct" / "solution.go"
    cases, php, skipped, different = compare(options.task, solution, options.count, options.seed)
    kinds = collections.Counter("throw" if "throw" in o else "return" for o in php.values())
    print(f"{options.task}：{len(cases)} 筆不重複輸入（{dict(kinds)}），另有 {skipped} 筆超出題目範圍、略過，和 PHP 不同 {len(different)} 筆")
    for args, expected, actual in different[:options.show]:
        print("  輸入", ", ".join(grade.show(grade.normalize(a)) for a in args))
        print("    PHP", grade.show(expected))
        print("    Go ", grade.show(actual))
    return 1 if different else 0


if __name__ == "__main__":
    sys.exit(main())
