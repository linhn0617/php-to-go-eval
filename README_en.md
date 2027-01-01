# PHP-to-Go evaluation set

**AI rewrites PHP as Go and the tests pass. Does it still behave the same?**

This project asks AI to rewrite 10 pieces of open-source PHP as Go, then compares each rewrite with the original PHP on inputs the AI never saw. Out of 360 attempts, 344 matched completely. Of the 16 that did not, 15 got every public test right; only the hidden cases caught them.

English | [繁體中文](./README.md)

[![CI](https://github.com/linhn0617/php-to-go-eval/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/linhn0617/php-to-go-eval/actions/workflows/ci.yml)

![The same input goes to the original PHP and to the Go written by AI, and the outputs are compared](./docs/how-it-works_en.svg)

## What did it catch?

All of these are programs the AI actually handed in. They compile, and they pass every public test.

| What the function does | Input | Original PHP | Go written by AI |
|---|---|---|---|
| Turns a file size into bytes | `" 2.5G"` (space in front) | `2684354560` | `0` |
| Writes a number as a fraction | `" 5.25 "` (spaces around it) | `5 1/4` | `0` |
| Shortens text to 8 characters | `東京都　千代田区丸の内一丁目` (with a full-width space) | `東京都…` | `東京都　千代田…` |
| Splits an HTTP header | `"", "abc"` (the first item is an empty quoted string) | two items | crashes |
| Turns a date into Excel's number | year `12024` | `-254869` | `-246833` |

The first two rows are the same mistake, and the most common one: in 7 of the 16 failures, the AI assumed that PHP does not skip spaces in front of a number.

## Results

| Model | Attempts | Matched PHP completely |
|---|---|---|
| Claude Sonnet 5.6 | 60 | 60 |
| Claude Haiku 5.5 | 300 | 284 |

**On other tasks, Sonnet fails too.** Five tasks were added later and Sonnet tried each one 3 times. 8 of those 15 attempts failed, and all 8 had passed every public test. Each of the 8 got at least one of these wrong: a very large integer, or a clock time that happens twice on the day daylight saving ends. Both come from PHP's internal rules, which the source code given in the task does not show. Three attempts per task is too few for a pass rate, and these are not in the table or in the 360; see [the tasks](#what-are-the-tasks) for details.

The points below are about the 360 attempts in the table:

- **Passing the tests does not mean behaving the same.** In 150 of the Haiku attempts the AI was given the public tests. 7 of those passed every public test and still failed hidden cases.
- **Does a list of PHP and Go differences help the AI? These numbers cannot tell.** With the original list the gap was 1 or 2 attempts, which chance can explain. A revised list had fewer failures, but it was written after seeing the AI's mistakes, and a second round that mixed both lists could not separate them either.
- **This does not show how much better Sonnet is than Haiku.** They ran under different sets of conditions. Under the same conditions it was 60/60 against 57/60.

The numbers for each condition, and what went wrong each time, are in the [full results](./docs/RESULTS.md) (in Chinese, like everything in `docs/`).

## How is right or wrong decided?

1. **PHP itself gives the right answers.** The original function runs on a fixed PHP version and its output is saved. Nobody writes the expected values by hand, and no other model is asked.
2. **There are two sets of cases.** The 360 attempts in the results table used 310 public cases, which the AI can test with (in some attempts they were withheld on purpose), and 383 hidden ones, used only for grading.
3. **One wrong case fails the attempt.** Every public and hidden case must match.

## Why trust these numbers?

- **The AI is kept away from the answers.** It works in a sandbox set up to block the network, the home folder, Docker and PHP. If a right answer ever shows up in its tool output, the attempt is thrown out; none of the 360 was. The sandbox is not airtight, and the [known limits](./docs/RESULTS.md#已知限制) say where.
- **The grader is tested too.** Each task has one correct solution, and across the 15 tasks there are 107 deliberately wrong ones, to check that the right ones pass and the wrong ones fail.
- **The right answers can be reproduced.** Every time the main branch on GitHub is updated, the PHP is run again there and the answers must be byte for byte the same; the grader's tests run too. The part that runs the models works only on macOS and is tested on the author's computer.
- **Every attempt is kept.** The code, cost and grading are in `runs/`, so you can grade them again.
- **The weak spots are written down.** Before the attempts, a model is asked to actually try to reach the answers. None of the 7 checks passed in full at the time: either the model refused, or some items were not tested (one passed only after the rules for reading it were changed and it was judged again). Some conditions were added after seeing earlier results. Details are in the [development log](./docs/DEVLOG.md) and the [full results](./docs/RESULTS.md).

## Try it

You need Python 3.12, Go 1.27, Docker and `jq`. Grading does not call any AI and costs nothing. Tested on an Apple silicon Mac and on ARM Linux.

**1. Get the project and the PHP image**

```sh
git clone https://github.com/linhn0617/php-to-go-eval
cd php-to-go-eval
docker pull php:8.4.29-cli-alpine@sha256:c9d55046ede7de592a7af08e95bad3d634c9872042ecc4dfc6c86309dc7a3f0e
```

**2. Grade one of the AI's answers**

```sh
jq -r .solution runs/03-size-to-bytes__no_cases_with_checklist__haiku__1.json > /tmp/solution.go
python3 grade.py 03-size-to-bytes /tmp/solution.go
```

**3. See what went wrong**

The report is in Chinese. It says that all 54 public cases passed, 39 of 40 hidden cases passed, and which input came out differently:

```
題目 03-size-to-bytes：未通過
公開案例 54/54
隱藏案例 39/40
判定：mismatch 1、pass 93
失敗的行為類別：numeric_padding 1

[hidden hid-06] mismatch（numeric_padding：整串前面有空白）
  輸入 " 2.5G"
  PHP  2684354560
  Go   0
```

To run the models yourself, regenerate the answers or run the tests, see the [usage guide](./docs/USAGE.md).

## What are the tasks?

| Task | From | Easy to get wrong |
|---|---|---|
| `01-compare-rules` | CodeIgniter 4 | how number-like strings compare |
| `02-date-to-excel` | PhpSpreadsheet | Excel treats 1900 as a leap year |
| `03-size-to-bytes` | yiisoft/strings | which strings count as numbers |
| `04-truncate` | nette/utils | counting characters, not bytes; what counts as a space |
| `05-query-parse` | guzzle/psr7 | missing is not the same as empty; numeric keys become integers |
| `06-array-merge` | yiisoft/arrays | arrays keep their order and number themselves |
| `07-format-time` | symfony/console | mixing integers and floats |
| `08-header-split` | symfony/http-foundation | Go's regular expressions lack syntax that PHP uses here |
| `09-parse-path` | yiisoft/strings | escape characters and byte positions |
| `10-fraction-format` | PhpSpreadsheet | printing and rounding floats |

Sonnet got all 10 of these right, so they cannot show where its limit is. Three more tasks (190 public and 116 hidden cases) were added; tasks 11 and 13 are much longer. **So far there is only a small trial**: 3 Sonnet attempts per task, 9 in all; 4 passed and 5 failed. Each failure got every public case right and missed a single hidden one, always involving very large integers. The results table does not include them:

| Task | From | Easy to get wrong |
|---|---|---|
| `11-yaml-inline` | symfony/yaml | a parser of almost 1,000 lines; the way a value is written decides its type, and error messages must match too |
| `12-multisort` | yiisoft/arrays | how PHP's built-in sort compares values of different types |
| `13-number-format` | PhpSpreadsheet | printing numbers in Excel formats, where several steps affect each other |

Because those failures all involved large integers, two more tasks cover time zones and text parsing (287 public and 78 hidden cases, none of them using large integers). Sonnet again made 3 attempts at each: all 3 passed on dotenv parsing, and all 3 failed on cron run dates while passing every public case. All three made the same mistake: on the day daylight saving ends, one clock time happens twice, and searching backwards missed one of them. This is also a small trial and is not included in the results table:

| Task | From | Easy to get wrong |
|---|---|---|
| `14-cron-run-dates` | dragonmantank/cron-expression | times that do not exist, or happen twice, when daylight saving changes |
| `15-dotenv-parse` | symfony/dotenv | quotes, escapes and variable expansion affect each other; error messages must point to the right place |

## What can it not tell you?

- **Not whether a whole system can be moved.** The tasks are small functions on their own, with no database, framework or old data.
- **"Same as before" is not "correct".** Odd behaviour has to be copied too, which is a common requirement when moving an old system.
- **The AI may have seen this code.** The tasks come from well-known open-source projects. Hidden cases reduce that effect but cannot rule it out.

## License

[MIT](./LICENSE) for what the author wrote. The PHP excerpts, and the public cases and expected values taken from upstream tests (in `tasks/` and `oracle/upstream_assertions.json`), belong to their own projects (MIT or BSD-3); see the `LICENSE` and `source.json` of each task. The Go code in `references/` and `runs/` is ported from those functions, so the original licenses apply to it as well.
