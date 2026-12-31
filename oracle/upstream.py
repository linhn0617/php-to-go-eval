#!/usr/bin/env python3
"""從固定 commit 的上游檔案取出 PHP 節錄、授權與公開案例，或檢查 repo 內的副本是否逐字相同。

    python3 -I oracle/upstream.py check            # 連網下載後比對
    python3 -I oracle/upstream.py check --dir DIR  # 用先前 --save 的檔案比對
    python3 -I oracle/upstream.py write --save DIR # 重新產生

下載的檔案只當文字讀取，這支程式不執行任何 PHP。
"""
import argparse
import base64
import calendar
import hashlib
import json
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

CODEIGNITER = ("codeigniter4/CodeIgniter4", "701cf7ba10b06639d323678ab1fb71d1c8e9b914")
GUZZLE = ("guzzle/psr7", "4243ec33b3f2f0e967d1f677e22ac92803a6007e")
SYMFONY = ("symfony/console", "ca9e455dab4dfbce4145917a602ac94630fecea8")
YII = ("yiisoft/strings", "c0c1362e16c178fcd4ee0d48cc8b8039dce99f37")
HTTP = ("symfony/http-foundation", "7c90173051051338c49bc6bfb900b3862f6c1a6f")
YII_ARRAYS = ("yiisoft/arrays", "5856bd14bdf408df21112666c2ff3b3e72a64086")
SHEET = ("PHPOffice/PhpSpreadsheet", "def352a2654012f85e79c0a77fef1a76d5988a16")
YAML = ("symfony/yaml", "fa430197397517102e6b2d70bcddf4286767b71e")
CRON = ("dragonmantank/cron-expression", "4189372ffeff09bf14f731f67a9de90c7b413ebe")
DOTENV = ("symfony/dotenv", "c3cfec636761ff829601e0a43c82c10189517829")
NETTE = ("nette/utils", "a3f9e75b5f669d6fa509343d14b450a66212c7a6")

# lines 是一段 (起, 迄)，或同一檔案的好幾段；好幾段時在 original.php 裡依序用一個空行隔開。
# dependency 是另一個檔案裡、函式實際會呼叫到的部分，存成 dependency.php；好幾個檔案時是一個 list，依序用一個空行隔開。
TASKS = {
    "01-compare-rules": {
        "repo": CODEIGNITER, "file": "system/Validation/Rules.php", "lines": [(83, 104), (140, 149), (225, 246)],
        "context": ["declare(strict_types=1);", "namespace CodeIgniter\\Validation;", "class Rules"],
        "test": "tests/system/Validation/RulesTest.php", "license": "LICENSE",
    },
    "02-date-to-excel": {
        "repo": SHEET, "file": "src/PhpSpreadsheet/Shared/Date.php", "lines": [(19, 20), (57, 57), (333, 367)],
        "context": ["namespace PhpOffice\\PhpSpreadsheet\\Shared;", "class Date"],
        "test": "tests/data/Shared/Date/FormattedPHPToExcel1900.php", "license": "LICENSE",
    },
    "03-size-to-bytes": {
        "repo": YII, "file": "src/NumericHelper.php", "lines": [(30, 60), (140, 166)],
        "context": ["declare(strict_types=1);", "namespace Yiisoft\\Strings;",
                    "use InvalidArgumentException;", "final class NumericHelper"],
        "test": "tests/NumericHelperTest.php", "license": "LICENSE.md",
    },
    "04-truncate": {
        "repo": NETTE, "file": "src/Utils/Strings.php",
        "lines": [(110, 128), (256, 276), (389, 400), (552, 586), (721, 741)],
        "context": ["<?php declare(strict_types=1);", "namespace Nette\\Utils;", "class Strings"],
        "dependency": {
            "file": "src/Utils/Callback.php", "lines": (21, 50),
            "context": ["namespace Nette\\Utils;", "final class Callback"],
        },
        "test": "tests/Utils/Strings.truncate().phpt", "license": "license.md",
    },
    "05-query-parse": {
        "repo": GUZZLE, "file": "src/Query.php", "lines": (13, 65),
        "context": ["declare(strict_types=1);", "namespace GuzzleHttp\\Psr7;", "final class Query"],
        "test": "tests/QueryTest.php", "license": "LICENSE",
    },
    "06-array-merge": {
        "repo": YII_ARRAYS, "file": "src/ArrayHelper.php", "lines": [(147, 160), (1392, 1423)],
        "context": ["declare(strict_types=1);", "namespace Yiisoft\\Arrays;", "final class ArrayHelper"],
        "test": "tests/ArrayHelper/MergeTest.php", "license": "LICENSE.md",
    },
    "07-format-time": {
        "repo": SYMFONY, "file": "Helper/Helper.php", "lines": (139, 179),
        "context": ["namespace Symfony\\Component\\Console\\Helper;",
                    "abstract class Helper implements HelperInterface"],
        "test": "Tests/Helper/HelperTest.php", "license": "LICENSE",
    },
    "08-header-split": {
        "repo": HTTP, "file": "HeaderUtils.php", "lines": [(45, 78), (153, 156), (287, 328)],
        "context": ["namespace Symfony\\Component\\HttpFoundation;", "class HeaderUtils"],
        "test": "Tests/HeaderUtilsTest.php", "license": "LICENSE",
    },
    "09-parse-path": {
        "repo": YII, "file": "src/StringHelper.php", "lines": (536, 616),
        "context": ["declare(strict_types=1);", "namespace Yiisoft\\Strings;",
                    "use InvalidArgumentException;", "final class StringHelper"],
        "test": "tests/StringHelperTest.php", "license": "LICENSE.md",
    },
    "10-fraction-format": {
        "repo": SHEET, "file": "src/PhpSpreadsheet/Style/NumberFormat/FractionFormatter.php", "lines": (7, 104),
        "context": ["namespace PhpOffice\\PhpSpreadsheet\\Style\\NumberFormat;",
                    "class FractionFormatter extends BaseFormatter"],
        "dependency": {
            "file": "src/PhpSpreadsheet/Style/NumberFormat/BaseFormatter.php", "lines": (9, 13),
            "context": ["namespace PhpOffice\\PhpSpreadsheet\\Style\\NumberFormat;", "abstract class BaseFormatter"],
        },
        "test": "tests/data/Style/NumberFormatFractions.php", "license": "LICENSE",
    },
    "11-yaml-inline": {
        "repo": YAML, "file": "Inline.php", "lines": [(27, 107), (284, 1178)],
        "context": ["namespace Symfony\\Component\\Yaml;", "use Symfony\\Component\\Yaml\\Exception\\ParseException;",
                    "use Symfony\\Component\\Yaml\\Tag\\TaggedValue;", "class Inline"],
        # 三個檔案都從 namespace 那一行取到檔尾，連同類別的宣告。
        "dependency": [
            {"file": "Exception/ParseException.php", "lines": (12, 121),
             "context": ["namespace Symfony\\Component\\Yaml\\Exception;", "class ParseException extends RuntimeException"]},
            {"file": "Unescaper.php", "lines": (12, 116),
             "context": ["namespace Symfony\\Component\\Yaml;", "class Unescaper"]},
            {"file": "ParserState.php", "lines": (12, 87),
             "context": ["namespace Symfony\\Component\\Yaml;", "final class ParserState"]},
        ],
        "test": "Tests/InlineTest.php", "license": "LICENSE",
    },
    "12-multisort": {
        "repo": YII_ARRAYS, "file": "src/ArraySorter.php", "lines": (60, 105),
        "context": ["declare(strict_types=1);", "namespace Yiisoft\\Arrays;", "use InvalidArgumentException;", "use function array_multisort;",
                    "final class ArraySorter"],
        "dependency": {
            "file": "src/ArrayHelper.php", "lines": [(210, 234), (782, 796), (1278, 1305), (1425, 1429)],
            "context": ["declare(strict_types=1);", "namespace Yiisoft\\Arrays;", "final class ArrayHelper"],
        },
        "test": "tests/ArraySorterTest.php", "license": "LICENSE.md",
    },
    "13-number-format": {
        "repo": SHEET, "file": "src/PhpSpreadsheet/Style/NumberFormat/NumberFormatter.php", "lines": (10, 321),
        "context": ["namespace PhpOffice\\PhpSpreadsheet\\Style\\NumberFormat;",
                    "class NumberFormatter extends BaseFormatter"],
        "dependency": {
            "file": "src/PhpSpreadsheet/Style/NumberFormat/BaseFormatter.php", "lines": (15, 24),
            "context": ["namespace PhpOffice\\PhpSpreadsheet\\Style\\NumberFormat;", "abstract class BaseFormatter"],
        },
        "test": "tests/data/Style/NumberFormat.php", "license": "LICENSE",
    },
    "14-cron-run-dates": {
        "repo": CRON, "file": "src/Cron/CronExpression.php", "lines": [(30, 79), (174, 253), (315, 383), (446, 590)],
        "context": ["declare(strict_types=1);", "namespace Cron;", "use DateTime;", "use DateTimeImmutable;", "use DateTimeInterface;",
                    "use DateTimeZone;", "use Exception;", "use InvalidArgumentException;", "use RuntimeException;", "class CronExpression"],
        # 九個檔案都從 namespace 那一行取到檔尾，連同介面或類別的宣告。
        "dependency": [
            {"file": f"src/Cron/{name}.php", "lines": lines, "context": ["namespace Cron;", declaration]}
            for name, lines, declaration in [
                ("FieldInterface", (5, 46), "interface FieldInterface"),
                ("AbstractField", (5, 345), "abstract class AbstractField implements FieldInterface"),
                ("MinutesField", (5, 104), "class MinutesField extends AbstractField"),
                ("HoursField", (5, 227), "class HoursField extends AbstractField"),
                ("DayOfMonthField", (5, 164), "class DayOfMonthField extends AbstractField"),
                ("MonthField", (5, 61), "class MonthField extends AbstractField"),
                ("DayOfWeekField", (5, 194), "class DayOfWeekField extends AbstractField"),
                ("FieldFactoryInterface", (3, 8), "interface FieldFactoryInterface"),
                ("FieldFactory", (5, 52), "class FieldFactory implements FieldFactoryInterface"),
            ]
        ],
        "test": "tests/Cron/CronExpressionTest.php", "more_tests": ["tests/Cron/DaylightSavingsTest.php"], "license": "LICENSE",
    },
    "15-dotenv-parse": {
        "repo": DOTENV, "file": "Dotenv.php", "lines": [(29, 45), (262, 309), (359, 774)],
        "context": ["namespace Symfony\\Component\\Dotenv;", "use Symfony\\Component\\Dotenv\\Exception\\FormatException;",
                    "use Symfony\\Component\\Dotenv\\Exception\\FormatExceptionContext;",
                    "use Symfony\\Component\\Process\\Exception\\ExceptionInterface as ProcessException;",
                    "use Symfony\\Component\\Process\\Process;", "final class Dotenv"],
        "dependency": [
            {"file": "Exception/FormatException.php", "lines": (12, 34),
             "context": ["namespace Symfony\\Component\\Dotenv\\Exception;",
                         "final class FormatException extends \\LogicException implements ExceptionInterface"]},
            {"file": "Exception/FormatExceptionContext.php", "lines": (12, 44),
             "context": ["namespace Symfony\\Component\\Dotenv\\Exception;", "final class FormatExceptionContext"]},
        ],
        "test": "Tests/DotenvTest.php", "license": "LICENSE",
    },
}


class Source:
    def __init__(self, directory, save):
        self.directory, self.save = directory, save

    def get(self, repo, name):
        path, sha = repo
        flat = f"{path}/{name}".replace("/", "__")
        if self.directory:
            return (self.directory / flat).read_bytes()
        url = f"https://raw.githubusercontent.com/{path}/{sha}/{name}"
        request = urllib.request.Request(url, headers={"User-Agent": "curl"})
        with urllib.request.urlopen(request, timeout=30) as response:
            data = response.read()
        if self.save:
            self.save.mkdir(parents=True, exist_ok=True)
            (self.save / flat).write_bytes(data)
        return data


# --- 讀取測試資料表裡的 PHP 字面值 ---

TOKEN = re.compile(r"""
    (?P<skip>\s+|//[^\n]*)
  | '(?P<sq>(?:[^'\\]|\\.)*)'
  | "(?P<dq>(?:[^"\\$]|\\[trn"\\$']|\$(?![A-Za-z_{]))*)"
  | hex2bin\('(?P<hex>(?:[0-9a-f]{2})*)'\)
  | (?P<inf>-?INF)
  | (?P<float>-?\d+(?:\.\d+(?:e[+-]?\d+)?|e[+-]?\d+))
  | (?P<int>-?\d+)
  | (?P<word>null|true|false)
  | (?P<punct>=>|\[|\]|,)
""", re.X | re.S)


def php_literal(text):
    """解析只含字串、數字、null、布林與陣列的 PHP 字面值，回傳帶型別標記的 JSON 值。"""
    tokens, pos = [], 0
    while pos < len(text):
        m = TOKEN.match(text, pos)
        if not m:
            raise ValueError(f"unsupported PHP literal near {text[pos:pos + 30]!r}")
        pos = m.end()
        kind = m.lastgroup
        if kind == "sq":
            # 單引號字串只有 \\ 與 \' 兩種跳脫，其他反斜線照留。
            tokens.append(("val", {"t": "str", "v": re.sub(r"\\([\\'])", r"\1", m["sq"])}))
        elif kind == "dq":  # 測試資料裡只用到這幾種跳脫，其他一律在比對 TOKEN 時就報錯
            tokens.append(("val", {"t": "str", "v": re.sub(
                r"\\(.)", lambda e: {"t": "\t", "r": "\r", "n": "\n", "'": "\\'"}.get(e[1], e[1]), m["dq"])}))
        elif kind == "hex":
            tokens.append(("val", {"t": "str", "b64": base64.b64encode(bytes.fromhex(m["hex"])).decode()}))
        elif kind == "inf":
            tokens.append(("val", {"t": "float", "v": m["inf"]}))
        elif kind in ("int", "float"):
            tokens.append(("val", {"t": kind, "v": m[kind]}))
        elif kind == "word":
            word = m["word"]
            tokens.append(("val", {"t": "null"} if word == "null" else {"t": "bool", "v": word == "true"}))
        elif kind == "punct":
            tokens.append((m["punct"], None))

    def value(i):
        kind, val = tokens[i]
        if kind == "val":
            return val, i + 1
        if kind != "[":
            raise ValueError(f"unexpected token {kind}")
        i, pairs, keyed = i + 1, [], False
        while tokens[i][0] != "]":
            item, i = value(i)
            if tokens[i][0] == "=>":
                keyed = True
                key = item
                item, i = value(i + 1)
            else:
                taken = [int(k["v"]) for k, _ in pairs if k["t"] == "int"]
                key = {"t": "int", "v": str(max(taken) + 1 if taken else 0)}
            pairs.append([array_key(key), item])
            if tokens[i][0] == ",":
                i += 1
        if keyed:
            return {"t": "map", "v": pairs}, i + 1
        return {"t": "list", "v": [p[1] for p in pairs]}, i + 1

    result, end = value(0)
    if end != len(tokens):
        raise ValueError("trailing tokens")
    return result


def array_key(key):
    if key["t"] == "str" and re.fullmatch(r"0|-?[1-9]\d{0,17}", key["v"]):
        return {"t": "int", "v": key["v"]}
    return key


def table(source, function, opener="return ["):
    """取出 data provider 裡每一列，附行號。"""
    start = source.index(f"function {function}(")
    begin = source.index(opener, start) + len(opener) - 1
    end = source.index("\n        ];", begin) + len("\n        ]")
    rows = php_literal(source[begin:end])["v"]
    lines = [i for i, line in enumerate(source.splitlines(), 1)
             if source.count("\n", 0, begin) + 1 < i <= source.count("\n", 0, end)
             and line.strip().startswith("[")]
    if len(lines) != len(rows):
        raise ValueError(f"{function}: {len(rows)} rows but {len(lines)} source lines")
    return list(zip(lines, (row["v"] for row in rows)))


def data_file(source):
    """整個檔案就是 return [...]; 的測試資料，每一列跨好幾行，可能有名稱當鍵。"""
    rows = php_literal(source[source.index("return [") + len("return "):source.rindex(";")])["v"]
    lines = [i for i, line in enumerate(source.splitlines(), 1) if re.fullmatch(r"    (?:'[^']*' => )?\[", line)]
    if len(lines) != len(rows):
        raise ValueError(f"{len(rows)} rows but {len(lines)} source lines")
    return list(zip(lines, (row[1]["v"] if isinstance(row, list) else row["v"] for row in rows)))


STRING = r"""'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*\""""


def phpt_string(literal):
    r""".phpt 斷言裡的字串：單引號只有 \\ 與 \' 兩種跳脫，雙引號只用到 \u{...}。"""
    body = literal[1:-1]
    if literal[0] == "'":
        return re.sub(r"\\([\\'])", r"\1", body)
    if "$" in body or "\\" in re.sub(r"\\u\{[0-9A-Fa-f]+\}", "", body):
        raise ValueError(f"unsupported PHP string {literal!r}")
    return re.sub(r"\\u\{([0-9A-Fa-f]+)\}", lambda m: chr(int(m[1], 16)), body)


def phpt_calls(source):
    """取出每一行 Assert::same(期望, Strings::truncate(...))，附行號。省略的第三個參數補上原函式的預設值。"""
    assign = re.compile(rf"\s*\$(\w+) = ({STRING});")
    call = re.compile(rf"\s*Assert::same\(({STRING}), Strings::truncate\("
                      rf"(\$\w+|{STRING}), (-?\d+)(?:, ({STRING}))?\)\);")
    variables, rows = {}, []
    for n, line in enumerate(source.splitlines(), 1):
        if m := assign.match(line):
            variables[m[1]] = phpt_string(m[2])
        elif m := call.match(line):
            expected, subject, limit, append = m.groups()
            subject = variables[subject[1:]] if subject.startswith("$") else phpt_string(subject)
            append = "\u2026" if append is None else phpt_string(append)
            rows.append((n, [subject, int(limit), append], phpt_string(expected)))
    if len(rows) != source.count("Assert::same("):
        raise ValueError(f"phpt: {len(rows)} rows but {source.count('Assert::same(')} assertions")
    return rows


def merge_cases(test):
    """MergeTest 的資料是測試方法裡的區域變數。只取呼叫 merge 的測試，和資料表裡不限深度的那一組。"""
    def literal(start, marker):
        begin = test.index(marker, start) + len(marker)
        return php_literal(test[begin:test.index(";\n", begin)])

    def line(index):
        return test.count("\n", 0, index) + 1

    rows = []
    for name, variables in [("testEmptyMerge", []), ("testMerge", ["a", "b", "c"]),
                            ("testMergeWithNullValues", ["a", "b"]),
                            ("testMergeIntegerKeyedArraysWithSameValue", ["a", "b", "c"])]:
        start = test.index(f"function {name}(")
        call = test.index("ArrayHelper::merge(", start)
        expected = literal(start, "$expected = ") if variables else {"t": "list", "v": []}
        rows.append((line(call), [literal(start, f"${v} = ") for v in variables], {"return": expected}))
    begin = test.index("'unlimited' => ")
    expected, depth = php_literal(
        test[begin + len("'unlimited' => "):test.index("'without-recursion'")].rstrip(" \n,"))["v"]
    if depth != {"t": "null"}:
        raise ValueError("the unlimited row has a depth limit")
    start = test.index("function testParametrizedMerge(")
    rows.append((line(begin), [literal(start, f"$array{n} = ") for n in (1, 2, 3)], {"return": expected}))
    return rows


def yaml_cases(test):
    """不帶旗標、只傳一個字串給 Inline::parse 的測試：資料表、NaN，以及固定寫法的例外測試。"""
    def swap(text, pattern, replacement, count=1):
        text, found = re.subn(pattern, replacement, text)
        if found != count:
            raise ValueError(f"{pattern}: {found} matches")
        return text

    # 資料表裡的運算式換成等值的字面值。每一種都算次數，上游改了就會報錯。
    start = test.index("function getTestsForParse(")
    end = test.index("\n    }\n", start)
    rows = test[start:end]
    rows = swap(rows, r"\\PHP_INT_SIZE === 4 \? '-7547547617' : ", "")
    rows = swap(rows, r"gmmktime\((\d+), (\d+), (\d+), (\d+), (\d+), (\d+)\)", lambda m: str(calendar.timegm(
        tuple(int(m[k]) for k in (6, 4, 5, 1, 2, 3)))), 5)
    rows = swap(rows, r"'\.str_repeat\('bar:', 150\)\.'", "bar:" * 150)
    rows = swap(rows, r"str_repeat\('bar:', 150\)\.'", "'" + "bar:" * 150)
    rows = swap(rows, r", -log\(0\)\]", ", INF]")
    rows = swap(rows, r", log\(0\)\]", ", -INF]")
    rows = swap(rows, r", \\INF\]", ", INF]", 3)
    rows = swap(rows, r", 646e444\]", ", INF]")
    rows = swap(rows, r", 12\.30e\+02\]", ", 1230.0]")
    rows = swap(rows, r", 0x4D2\]", ", 1234]", 2)
    rows = swap(rows, r", 0o2333\]", ", 1243]", 2)
    test = test[:start] + rows + test[end:]
    cases = [(n, [r[0]], {"return": r[1]}) for n, r in table(test, "getTestsForParse")]

    start = test.index("function getNanRepresentations(")
    for m in re.compile(r"        yield \[('[^']*')\];").finditer(test, start, test.index("\n    }\n", start)):
        cases.append((test.count("\n", 0, m.start()) + 1, [php_literal(m[1])], {"return": {"t": "float", "v": "NAN"}}))

    # expectExceptionMessage 只要求訊息包含這一段，所以標成 message_part。
    thrown = re.compile(rf"        \$this->expectException\(ParseException::class\);\n"
                        rf"        \$this->expectExceptionMessage\(({STRING})\);\n\n?"
                        rf"        Inline::parse\(({STRING})\);\n    }}")
    for m in thrown.finditer(test):
        cases.append((test.count("\n", 0, m.start(2)) + 1, [php_literal(m[2])], {"throw": {
            "class": "Symfony\\Component\\Yaml\\Exception\\ParseException", "message_part": php_literal(m[1])}}))
    if len(cases) != 117:
        raise ValueError(f"expected 117 YAML cases, found {len(cases)}")
    return cases


SORT = {"SORT_REGULAR": 0, "SORT_NUMERIC": 1, "SORT_STRING": 2, "SORT_DESC": 3, "SORT_ASC": 4, "SORT_NATURAL": 6,
        "SORT_FLAG_CASE": 8}


def sort_cases(test):
    """ArraySorterTest 裡資料是陣列、鍵是字串的呼叫，常數換成數值。物件與 Closure 的測試不收。"""
    def flags(text):
        text = re.sub(r"SORT_\w+(?: \| SORT_\w+)*", lambda m: str(sum(SORT[x] for x in m[0].split(" | "))), text)
        return php_literal(f"[{text}]")["v"]

    defaults = [i(SORT["SORT_ASC"]), i(SORT["SORT_REGULAR"])]
    rows = []
    call = re.compile(r"ArraySorter::multisort\(\$(\w+), (.+)\);")
    for name in ("testMultisort", "testMultisortUseSort"):
        begin = test.index(f"function {name}(")
        body = test[begin:test.index("\n    }\n", begin)]
        for m in call.finditer(body):
            start = body.rindex(f"${m[1]} = [", 0, m.start())
            data = php_literal(body[start + len(m[1]) + 4:body.index(";\n", start)])
            wanted = m[2]
            if "$orders" in wanted:
                start = body.rindex("$orders = [", 0, m.start())
                pairs = re.findall(r"'(\w+)' => (SORT_\w+)", body[start:body.index("];", start)])
                wanted = f"[{', '.join(repr(k) for k, _ in pairs)}], [{', '.join(v for _, v in pairs)}]"
            args = flags(wanted)
            # 測試逐列 assertEquals；空陣列那一筆直接比整個結果。同一個 $array 連續排兩次時，第二次的輸入是第一次的結果。
            after = body[m.end():]
            after = after[:after.index("ArraySorter::")] if "ArraySorter::" in after else after
            expected = [php_literal(e) for e in re.findall(r"assertEquals\((\[.*\]), \$array\[\d\]\);", after)]
            if len(expected) != len(data["v"]):
                raise ValueError(f"{name}: {len(expected)} assertions for {len(data['v'])} rows")
            previous = rows[-1] if rows and rows[-1][3] == (name, start) else None
            rows.append((test.count("\n", 0, begin + m.start()) + 1,
                         [previous[2]["return"] if previous else data, *args, *defaults[len(args) - 1:]],
                         {"return": {"t": "list", "v": expected}}, (name, start)))
    begin = test.index("function testMultisortInvalidArgumentExceptionDirection(")
    m = call.search(test, begin)
    message = re.compile(rf"expectExceptionMessage\(({STRING})\)").search(test, begin)
    rows.append((test.count("\n", 0, m.start()) + 1,
                 [php_literal("['foo' => 'bar']"), *flags(m[2]), defaults[1]],
                 {"throw": {"class": "InvalidArgumentException", "message": php_literal(message[1])}}, None))
    if len(rows) != 8:
        raise ValueError(f"expected 8 sort cases, found {len(rows)}")
    return [row[:3] for row in rows]


def number_cases(source):
    """上游的資料表是給外層的 Formatter::toFormattedString 用的。只取外層會原封不動轉給 NumberFormatter::format 的列。

    外層會先處理分段（;）、百分比、日期字元、文字（@）、底線、反斜線、顏色，以及引號裡的小數點；用到這些的都不收。
    數值寫成字串、格式寫成常數的列也不收。預期結果用 str_repeat 補零的，先展開成一般字串。
    """
    source = re.sub(r"' \. str_repeat\('0', (\d+)\)(?: \. '|(?=,))",
                    lambda m: "0" * int(m[1]) + ("" if m[0].endswith("'") else "'"), source)
    row = re.compile(rf"^    (?:'[^'\n]*' => )?\[\s*({STRING}),\s*(-?\d+(?:\.\d+)?(?:e[+-]?\d+)?),\s*('(?:[^'\\]|\\.)*'),?\s*(?://[^\n]*\s*)?\],", re.M)
    cases, seen = [], set()
    for m in row.finditer(source):
        result, value, pattern = (php_literal(m[k]) for k in (1, 2, 3))
        text = pattern["v"]
        bare = re.sub(r'"[^"]*"', "", text)
        plain = (not re.search(r"[;%@_\\/]|\"[^\"]*\.[^\"]*\"", text) and not re.search(r"\[(?!\$)|\[\$-", text)
                 and not re.search(r"[hmsdy](?![^\[]*\])", bare, re.I) and re.search(r"[0#?]", bare))
        if plain and (value["v"], text) not in seen:
            seen.add((value["v"], text))
            cases.append((source.count("\n", 0, m.start()) + 1, [value, pattern], {"return": result}))
    if len(cases) != 65:
        raise ValueError(f"expected 65 number cases, found {len(cases)}")
    return cases


def cron_cases(test, zones):
    """CronExpressionTest 的資料表與固定寫法的斷言（沒有寫時區，PHP 內建的預設是 UTC），加上 DaylightSavingsTest。

    不收的有：用「現在」當起點的、只測 isDue 的、只斷言第幾個結果的（第二個參數不是 0）、只斷言分鐘的、改掉迭代上限的，
    以及現在時間用另一個時區表示的（題目說明排除了）。
    參數統一成：運算式、現在時間（帶時差）、時區、要幾個、往回找、可不可以是現在。
    """
    def case(line, expression, current, zone, dates, invert, allow, total=None):
        return (line, [s(expression), s(current), s(zone), i(len(dates) if total is None else total), b(invert), b(allow)],
                {"return": {"t": "list", "v": [s(d) for d in dates]}})

    def utc(text):
        return (text if " " in text else text + " 00:00:00") + "+00:00"

    def exact(text):  # DaylightSavingsTest 只寫到分鐘
        return f"{text[:16]}:00{text[16:]}"

    rows = [case(n, r[0]["v"], utc(r[1]["v"]), "UTC", [utc(r[2]["v"])], False, True)
            for n, r in table(re.sub(r"strtotime\(('[^']*')\)", r"\1", test), "scheduleProvider")]

    def single(snippet, *args, **options):
        rows.append(case(line_of(test, snippet), *args, **options))

    single("], $cron->getMultipleRunDates(4, '2008-11-09 00:00:00', false, true));", "*/2 * * * *", utc("2008-11-09"), "UTC",
           [utc(f"2008-11-09 00:0{m}:00") for m in (0, 2, 4, 6)], False, True)
    single('$runs = $cron->getMultipleRunDates(5, date("2019-10-10 23:20:00"), false, true);', "30 0 1 * 1", utc("2019-10-10 23:20:00"), "UTC",
           [utc(f"2019-{d} 00:30:00") for d in ("10-14", "10-21", "10-28", "11-01", "11-04")], False, True)
    single('$this->assertEquals(new DateTime("2021-07-21 00:00:00"), $cron->getNextRunDate($date));', "0 0 13 * 3", utc("2021-07-15"), "UTC",
           [utc("2021-07-21")], False, False)
    single('$this->assertEquals(new DateTime("2021-07-14 00:00:00"), $cron->getPreviousRunDate($date));', "0 0 13 * 3", utc("2021-07-15"), "UTC",
           [utc("2021-07-14")], True, False)
    single("$cron->getPreviousRunDate('2011-08-22 00:00:00')", "0 0 27 JAN *", utc("2011-08-22"), "UTC", [utc("2011-01-27")], True, False)
    single("$nextRunDate = $e->getNextRunDate(new DateTime('2014-04-07 00:00:00'));", "* * * */123 *", utc("2014-04-07"), "UTC",
           [utc("2014-04-07 00:01:00")], False, False)
    single("$nextRunDate = $e->getNextRunDate(new DateTime('2014-05-07 00:00:00'));", "* * * */123 *", utc("2014-05-07"), "UTC",
           [utc("2015-04-01")], False, False)
    single("$next = $e->getNextRunDate(new \\DateTime('2022-10-30', new \\DateTimeZone('Europe/Berlin')));", "0 0 1 * *",
           "2022-10-30 00:00:00+02:00", "Europe/Berlin", ["2022-11-01 00:00:00+01:00"], False, False)
    single("$prev = $e->getPreviousRunDate(new DateTime('2020-10-23 15:31:45', new \\DateTimeZone('Europe/Berlin')));", "* * * * 2",
           "2020-10-23 15:31:45+02:00", "Europe/Berlin", ["2020-10-20 23:59:00+02:00"], True, False)
    single("$expected = new \\DateTime('2021-11-01 01:15:00');", "15 1 1 9,11 *", utc("2022-08-20 03:44:02"), "UTC", [utc("2021-11-01 01:15:00")], True, False)
    single("$e = new CronExpression('0 20 L 6,12 ?');", "0 20 L 6,12 ?", utc("2022-08-20 03:44:02"), "UTC", [utc("2022-12-31 20:00:00")], False, False)
    single("$nextRun = $cron->getNextRunDate('2008-11-09 08:00:00');", "@weekly", utc("2008-11-09 08:00:00"), "UTC", [utc("2008-11-16")], False, False)
    single('$this->assertEquals($date, $cron->getNextRunDate("2019-03-03 08:00:00"));', "@weekly", utc("2019-03-03 08:00:00"), "UTC",
           [utc("2019-03-10")], False, False)
    single("$current = new DateTime('2011-09-27 10:10:54');", "* * * * *", utc("2011-09-27 10:10:54"), "UTC", [utc("2011-09-27 10:11:00")], False, False)
    single("$cron->getPreviousRunDate('2013-03-17 00:00:00')", "@weekly", utc("2013-03-17"), "UTC", [utc("2013-03-10")], True, False)
    single("$next = $e->getNextRunDate(new DateTime('2020-10-23 15:31:45', new \\DateTimeZone('Europe/Berlin')));", "* * * * 2",
           "2020-10-23 15:31:45+02:00", "Europe/Berlin", ["2020-10-27 00:00:00+01:00"], False, False)
    single("$expected = new \\DateTime('2022-09-01 01:15:00');", "15 1 1 9,11 *", utc("2022-08-20 03:44:02"), "UTC", [utc("2022-09-01 01:15:00")], False, False)
    single("$expected = new \\DateTime('2022-06-30 20:00:00');", "0 20 L 6,12 ?", utc("2022-08-20 03:44:02"), "UTC", [utc("2022-06-30 20:00:00")], True, False)
    single("$e = new CronExpression('0 20 L 6,12 0-6');\n        $expected = new \\DateTime('2022-12-01 20:00:00');", "0 20 L 6,12 0-6",
           utc("2022-08-20 03:44:02"), "UTC", [utc("2022-12-01 20:00:00")], False, False)
    single("$e = new CronExpression('0 20 * 6,12 *');\n        $expected = new \\DateTime('2022-12-01 20:00:00');", "0 20 * 6,12 *",
           utc("2022-08-20 03:44:02"), "UTC", [utc("2022-12-01 20:00:00")], False, False)
    single("$prev = $cron->getPreviousRunDate(new \\DateTimeImmutable('2021-09-07T09:36:00Z'));", "0 0 1 1 *", utc("2021-09-07 09:36:00"), "UTC",
           [utc("2021-01-01")], True, False)

    # 訊息只有第一筆有斷言；第二筆上游只要求例外類別。
    for snippet, expression, message in [("$e = new CronExpression('0 * * * * ? *');", "0 * * * * ? *", "6 is not a valid position"),
                                         ("$cron = new CronExpression('* * * 1');", "* * * 1", "")]:
        line, args, _ = case(line_of(test, snippet), expression, utc("2020-01-01"), "UTC", [], False, True, total=1)
        rows.append((line, args, {"throw": {"class": "InvalidArgumentException", "message_part": s(message)}}))
    first_file = len(rows)

    # 標了 RequiresPhp('<=8.0.22') 的測試，上游在 8.1 以後就跳過，不收。
    functions = re.split(r"\n    (?=(?:public|protected) (?:static )?function )", zones)
    offset, skip = functions[0].count("\n") + 1, "#[RequiresPhp" in functions[0][-200:]
    call = re.compile(r'\$dtCurrent = \$this->createDateTimeExactly\("([^"]+)", \$tz\);'
                      r'|\$dtExpected = \$this->createDateTimeExactly\("([^"]+)", \$tz\);'
                      r'|\$tz = new \\DateTimeZone\("([^"]+)"\);|(?:\$expression = |new CronExpression\()"([^"]+)"'
                      r'|assertEquals\(\$dtExpected, \$cron->get(Next|Previous)RunDate\(\$dtCurrent(?:, 0, (true|false), \$tz->getName\(\))?\)\);')
    for body in functions[1:]:
        if not skip and "foreach" not in body and "getMultipleRunDates" not in body and "testIssue111" not in body:
            current = expected = zone = expression = None
            for m in call.finditer(body):
                current, expected, zone, expression = m[1] or current, m[2] or expected, m[3] or zone, m[4] or expression
                if m[5]:
                    rows.append(case(offset + body.count("\n", 0, m.start()), expression, exact(current), zone, [exact(expected)],
                                     m[5] == "Previous", m[6] == "true"))
        offset, skip = offset + body.count("\n") + 1, "#[RequiresPhp" in body[-200:]
    begin = zones.index("$examples = [")
    for m in re.compile(r'\["([^"]+)", "([^"]+)", "([^"]+)"\]').finditer(zones, begin, zones.index("];", begin)):
        rows.append(case(zones.count("\n", 0, m.start()) + 1, m[1], exact(m[2]), "Australia/Lord_Howe", [exact(m[3])], False, False))
    begin = zones.index("function dayLightSavingExamples(")
    example = re.compile(r'yield \'[^\']+\' => \[\s+"([^"]+)",\s+\[([^\]]+)\],\s+new \\DateTimeZone\("([^"]+)"\),\s+"([^"]+)",\s+"([^"]+)",')
    for m in example.finditer(zones, begin, zones.index("\n    }\n", begin)):  # 往後與往前各找一次，筆數相同、順序相反
        dates, line = [exact(d) for d in re.findall(r'"([^"]+)"', m[2])], zones.count("\n", 0, m.start()) + 1
        rows.append(case(line, m[1], exact(m[4]), m[3], dates, False, True))
        rows.append(case(line, m[1], exact(m[5]), m[3], dates[::-1], True, True))

    # 寫法不同、上面的樣式認不出來的四個測試，逐筆列出。多筆的結果上游只要求「都有出現」，這裡照時間順序寫。
    def dst(snippet, *args, **options):
        rows.append(case(line_of(zones, snippet), *args, **options))

    dst('"!Y-m-d H:i:s", "2021-03-28 14:55:03", $tz);', "0 1 * * 0", "2021-03-28 14:55:03+01:00", "Europe/London",
        ["2021-03-28 02:00:00+01:00"], True, False)
    howe = "Australia/Lord_Howe"
    dst('$dtCurrent = $this->createDateTimeExactly("2026-10-04 01:59+10:30", $tz);', "30 2 * * *", exact("2026-10-04 01:59+10:30"), howe,
        [exact("2026-10-03 02:30+10:30")], True, True)
    late = ["2026-10-04 02:31+11:00", "2026-10-04 03:00+11:00", "2026-10-04 23:00+11:00", "2026-10-05 02:29+11:00"]
    for current in late:
        dst("foreach ([" + ", ".join(f'"{d}"' for d in late) + "] as $dtString) {", "30 2 * * *", exact(current), howe,
            [exact("2026-10-04 02:30+11:00")], True, True)
    dst('$dtCurrent = $this->createDateTimeExactly("2026-10-04 03:00+11:00", $tz);', "0 2 * * *", exact("2026-10-04 03:00+11:00"), howe,
        [exact("2026-10-03 02:00+10:30")], True, True)
    for name, nth, expression in [("testOffsetIncrementsEveryOtherHour", 0, "0 */2 * * *"), ("testOffsetIncrementsEveryOtherHour", 1, "0 1-23/2 * * *"),
                                  ("testOffsetIncrementsMidnight", 0, "@hourly"), ("testOffsetDecrementsMidnight", 0, "@hourly")]:
        begin = zones.index(f"function {name}(")
        body = zones[begin:zones.index("\n    }\n", begin)]
        if re.findall(r"\$expression = [\"']([^\"']+)", body)[nth] != expression:
            raise ValueError(name)
        zone = re.search(r'DateTimeZone\("([^"]+)"\)', body)[1]
        listed = list(re.finditer(r"\$expected = \[(.*?)\];", body, re.S))[nth]
        dates = [exact(d) for d in re.findall(r'"([^"]+)"', listed[1])]
        line = zones.count("\n", 0, begin + listed.start()) + 1
        rows.append(case(line, expression, dates[0], zone, dates, False, True))
        rows.append(case(line, expression, dates[-1], zone, dates[::-1], True, True))

    unique = {}
    for n, row in enumerate(rows):
        unique.setdefault(json.dumps(row[1]), (*row, int(n >= first_file)))
    if (len(rows), len(unique)) != CRON_ROWS:
        raise ValueError(f"cron: {len(rows)} rows, {len(unique)} unique")
    return list(unique.values())


CRON_ROWS = (134, 130)  # 全部、去掉重複之後


def dotenv_cases(test):
    """兩張資料表，加上表外面那一段執行 shell 指令的案例裡，唯一被跳脫、不會真的執行的一筆。

    其餘會執行指令的不收；用到環境變數的三筆也不收。
    """
    newline = "\ue000"  # '...'."\n..." 的串接先換成一個佔位字元，行號才不會變
    test, joined = re.subn(r"""'\."((?:\\n)?)([^"\\$\n]*)"(?=[,\]])""", lambda m: (newline if m[1] else "") + m[2] + "'", test)
    test, repeated = re.subn(r"'\.str_repeat\('\$\{', 30\)", "${" * 30 + "'", test)
    if (joined, repeated) != (3, 1):
        raise ValueError(f"dotenv: {joined} joins, {repeated} repeats")

    def fix(value):
        return s(value["v"].replace(newline, "\n"))

    rows = [(n, [fix(r[0])], {"return": r[1]}) for n, r in table(test, "getEnvData", "$tests = [")
            if not re.search(r"\$(?:LOCAL|REMOTE|SERVERVAR)\b", r[0]["v"])]
    rows += [(n, [fix(r[0])], {"throw": {"class": "Symfony\\Component\\Dotenv\\Exception\\FormatException", "message": r[1]}})
             for n, r in table(test, "getEnvDataWithFormatErrors", "$tests = [")]
    rows.append((line_of(test, """['FOO="\\\\\\\\\\\\$(echo hi)"', ['FOO' => '\\$(echo hi)']],"""), [s('FOO="\\\\\\$(echo hi)"')],
                 {"return": {"t": "map", "v": [[s("FOO"), s("\\$(echo hi)")]]}}))
    if len(rows) != DOTENV_ROWS:
        raise ValueError(f"dotenv: {len(rows)} rows")
    return rows


DOTENV_ROWS = 157


def line_of(source, snippet):
    if source.count(snippet) != 1:
        raise ValueError(f"expected exactly one {snippet!r}")
    return source.count("\n", 0, source.index(snippet)) + 1


def s(v):
    return {"t": "str", "v": v}


def i(v):
    return {"t": "int", "v": str(v)}


def b(v):
    return {"t": "bool", "v": v}


def public_cases(task, test, *more):
    """回傳 [(行號, 參數, 原測試的斷言)]；案例分散在好幾個測試檔時，最後多一項是第幾個檔案。"""
    if task == "01-compare-rules":
        # 原測試把參數嵌進 "greater_than[{$second}]" 再跑整個驗證流程；$second 是 null 時函式收到的是空字串。
        # 這裡改成直接呼叫：[方法名, 值, 參數]。testNotInList 用的是另一個函式，不收。
        return [(n, [s(rule), value, s("") if param["t"] == "null" else param], {"return": result})
                for provider, rule in [("provideGreaterThan", "greater_than"),
                                       ("provideGreaterThanEqual", "greater_than_equal_to"),
                                       ("provideLessThan", "less_than"),
                                       ("provideLessThanEqual", "less_than_equal_to"),
                                       ("provideInList", "in_list")]
                for n, (value, param, result) in table(test, provider, "yield from [")]
    if task == "02-date-to-excel":
        # 資料表只給前 3 或 6 個引數，其餘補上 PHP 簽名的預設值（時分秒 0、calendar null）。
        defaults = [i(0), i(0), i(0), {"t": "null"}]
        return [(n, r[1:] + defaults[len(r) - 4:], {"return": r[0]}) for n, r in data_file(test)]
    if task == "04-truncate":
        return [(n, [s(a), i(m), s(e)], {"return": s(r)}) for n, (a, m, e), r in phpt_calls(test)]
    if task == "05-query-parse":
        rows = [(n, [r[0], b(True)], {"return": r[1]}) for n, r in table(test, "parseQueryProvider")]

        def single(snippet, args, key, val):
            rows.append((line_of(test, snippet), args, {"return": {"t": "map", "v": [[s(key), s(val)]]}}))
        line_of(test, "$str = 'foo%20=bar';")
        single("self::assertSame(['foo%20' => 'bar'], $data);", [s("foo%20=bar"), b(False)], "foo%20", "bar")
        single("Psr7\\Query::parse('var=foo+bar', PHP_QUERY_RFC3986);", [s("var=foo+bar"), i(2)], "var", "foo+bar")
        single("Psr7\\Query::parse('var=foo+bar', PHP_QUERY_RFC1738);", [s("var=foo+bar"), i(1)], "var", "foo bar")
        return rows
    if task == "03-size-to-bytes":
        name = "dataConvertHumanReadableSizeToBytes"
        return ([(n, r[:1], {"return": r[1]}) for n, r in table(test, name)]
                + [(n, r[:1], {"throw": {"class": "InvalidArgumentException", "message": r[1]}})
                   for n, r in table(test, name + "WithInvalidStrings")])
    if task == "06-array-merge":
        return merge_cases(test)
    if task == "11-yaml-inline":
        return yaml_cases(test)
    if task == "12-multisort":
        return sort_cases(test)
    if task == "13-number-format":
        return number_cases(test)
    if task == "14-cron-run-dates":
        return cron_cases(test, *more)
    if task == "15-dotenv-parse":
        return dotenv_cases(test)
    if task == "08-header-split":
        return [(n, r[1:], {"return": r[0]}) for n, r in table(test, "provideHeaderToSplit")]
    if task == "10-fraction-format":
        return [(n, r[1:], {"return": r[0]}) for n, r in data_file(test)]
    if task == "07-format-time":
        return [(n, [r[0], r[2]], {"return": r[1]}) for n, r in table(test, "formatTimeProvider")]
    rows = [(n, r[:4], {"return": r[4]}) for n, r in table(test, "dataParsePath")]
    for snippet, args, message in [
        ("StringHelper::parsePath('key1..key2.key3', '..');", ["key1..key2.key3", "..", "\\"],
         "Only 1 character is allowed for delimiter."),
        ("StringHelper::parsePath('key1.key2.key3', '.', '//');", ["key1.key2.key3", ".", "//"],
         "Only 1 escape character is allowed."),
        ("StringHelper::parsePath('key1.key2.key3', '.', '.');", ["key1.key2.key3", ".", "."],
         "Delimiter and escape character must be different."),
    ]:
        line_of(test, message)
        rows.append((line_of(test, snippet), [s(a) for a in args] + [b(False)],
                     {"throw": {"class": "InvalidArgumentException", "message": s(message)}}))
    return rows


def dump_cases(task, cases):
    body = ",\n".join("    " + json.dumps(c, ensure_ascii=False) for c in cases)
    return f'{{\n  "task": "{task}",\n  "cases": [\n{body}\n  ]\n}}\n'.encode()


def excerpt_of(source, repo, spec):
    """回傳 (整個檔案, 節錄, 有幾段就幾個網址)。"""
    full = source.get(repo, spec["file"])
    lines = full.splitlines(keepends=True)
    for context in spec["context"]:
        if (context + "\n").encode() not in lines:
            raise ValueError(f"{spec['file']}: upstream file lacks line {context!r}")
    ranges = spec["lines"] if isinstance(spec["lines"], list) else [spec["lines"]]
    excerpt = b"\n".join(b"".join(lines[first - 1:last]) for first, last in ranges)
    path, sha = repo
    return full, excerpt, [f"https://github.com/{path}/blob/{sha}/{spec['file']}#L{a}-L{b}" for a, b in ranges]


def build(source):
    files, assertions = {}, {}
    for task, spec in TASKS.items():
        repo, sha = spec["repo"]
        full, excerpt, urls = excerpt_of(source, spec["repo"], spec)
        test = source.get(spec["repo"], spec["test"]).decode()
        meta = {
            "repo": repo, "commit": sha, "file": spec["file"], "lines": spec["lines"],
            "url": urls if isinstance(spec["lines"], list) else urls[0],
            "test_url": f"https://github.com/{repo}/blob/{sha}/{spec['test']}",
            "file_context": spec["context"],
            "excerpt_sha256": hashlib.sha256(excerpt).hexdigest(),
            "full_file_sha256": hashlib.sha256(full).hexdigest(),
        }
        if "dependency" in spec:
            single = isinstance(spec["dependency"], dict)
            parts, notes = [], []
            for other in [spec["dependency"]] if single else spec["dependency"]:
                other_full, other_excerpt, other_urls = excerpt_of(source, spec["repo"], other)
                parts.append(other_excerpt)
                notes.append({
                    "file": other["file"], "lines": other["lines"],
                    "url": other_urls if isinstance(other["lines"], list) else other_urls[0],
                    "file_context": other["context"],
                    "excerpt_sha256": hashlib.sha256(other_excerpt).hexdigest(),
                    "full_file_sha256": hashlib.sha256(other_full).hexdigest(),
                })
            files[f"tasks/{task}/dependency.php"] = b"\n".join(parts)
            meta["dependency"] = notes[0] if single else notes
        names = [spec["test"], *spec.get("more_tests", [])]
        more = [source.get(spec["repo"], name).decode() for name in names[1:]]
        cases, asserted = [], {}
        for n, (line, args, outcome, *which) in enumerate(public_cases(task, test, *more), 1):
            case_id = f"pub-{n:02d}"
            cases.append({"id": case_id, "source": f"{names[which[0] if which else 0]}:{line}", "args": args})
            asserted[case_id] = outcome
        files[f"tasks/{task}/original.php"] = excerpt
        files[f"tasks/{task}/source.json"] = (json.dumps(meta, indent=2) + "\n").encode()
        files[f"tasks/{task}/LICENSE"] = source.get(spec["repo"], spec["license"])
        files[f"tasks/{task}/public_cases.json"] = dump_cases(task, cases)
        assertions[task] = asserted
    files["oracle/upstream_assertions.json"] = (json.dumps(assertions, ensure_ascii=False, indent=1) + "\n").encode()
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["check", "write"])
    parser.add_argument("--dir", type=Path, help="改讀這個目錄裡的上游檔案，不連網")
    parser.add_argument("--save", type=Path, help="把下載的上游檔案存到這個目錄")
    options = parser.parse_args()
    bad = 0
    for name, data in build(Source(options.dir, options.save)).items():
        path = ROOT / name
        if options.action == "write":
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            print("wrote", name)
        elif path.exists() and path.read_bytes() == data:
            print("same ", name)
        else:
            print("DIFF ", name)
            bad = 1
    return bad


if __name__ == "__main__":
    sys.exit(main())
