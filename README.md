# PHP 轉 Go 評估集

**AI 把 PHP 改寫成 Go，測試都過了，行為真的一樣嗎？**

這個專案請 AI 改寫 10 段開源專案的 PHP 函式，再用它沒看過的輸入，逐筆和原本的 PHP 比對。360 次作答裡有 344 次完全一致；沒過的 16 次，有 15 次連一筆公開測試都沒錯，靠隱藏案例才抓得到。

[English](./README_en.md) | 繁體中文

[![CI](https://github.com/linhn0617/php-to-go-eval/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/linhn0617/php-to-go-eval/actions/workflows/ci.yml)

![同一筆輸入分別交給原本的 PHP 和 AI 改寫的 Go，逐筆比對輸出](./docs/how-it-works.svg)

## 抓到了什麼？

下面都是 AI 實際交出來的程式：能編譯，公開測試也全過。

| 函式在做什麼 | 輸入 | 原本的 PHP | AI 改寫的 Go |
|---|---|---|---|
| 把檔案大小換成位元組 | `" 2.5G"`（前面有空白） | `2684354560` | `0` |
| 把數字寫成分數 | `" 5.25 "`（前後有空白） | `5 1/4` | `0` |
| 把文字截短到 8 個字 | `東京都　千代田区丸の内一丁目`（中間是全形空格） | `東京都…` | `東京都　千代田…` |
| 拆開 HTTP 標頭 | `"", "abc"`（第一項是空的引號） | 拆成兩項 | 程式當掉 |
| 把日期換成 Excel 的數字 | 年份 `12024` | `-254869` | `-246833` |

前兩列是同一種錯，也最常見：16 次裡有 7 次，AI 以為 PHP 不會跳過數字前面的空白。

## 結果

| 模型 | 作答 | 和 PHP 完全一致 |
|---|---|---|
| Claude Sonnet 5.6 | 60 次 | 60 次 |
| Claude Haiku 5.5 | 300 次 | 284 次 |

- **測試全過不代表行為一樣。** 拿得到公開測試的 Haiku 作答有 150 次，其中 7 次公開測試全過、隱藏案例卻沒過。
- **給 AI 一份「PHP 與 Go 差在哪」的清單有沒有用，分不出來。** 原版清單的差距只有 1 到 2 次，在隨機範圍內。新版清單錯得少一些，但它是看過 AI 的錯誤後才補的，和原版混在一起重跑時也分不出高下。
- **不能直接說 Sonnet 比 Haiku 強多少。** 兩者跑的條件不同；相同條件下是 60/60 對 57/60。

每種條件的數字、每次錯在哪，見[完整結果](./docs/RESULTS.md)。

## 怎麼判定對錯？

1. **標準答案是 PHP 自己跑出來的。** 固定 PHP 版本執行原本的函式，把輸出存下來。不是人寫的期望值，也不是另一個模型的意見。
2. **案例分兩份。** 上面的結果用了 310 筆公開案例，附給 AI 自己測（有一部分作答刻意不給）；另外 383 筆隱藏，只在評分時用。
3. **差一筆就不算通過。** 一題要公開與隱藏案例全部一致，才算和 PHP 一樣。

## 為什麼可以相信這些數字？

- **擋住 AI 偷看答案。** 作答時關在沙盒裡，設定成不能連網、不能讀家目錄、不能用 Docker 或 PHP；工具輸出裡一旦出現標準答案，那次就作廢。360 次沒有一次作廢。沙盒不是滴水不漏，擋不住的部分寫在[已知限制](./docs/RESULTS.md#已知限制)。
- **評分器本身被測過。** 每題有一份正確的實作，全部 15 題共有 107 份故意寫錯的，確認該過的會過、該錯的會錯。
- **標準答案可以重現。** 每次更新 GitHub 上的主分支，都會重新執行 PHP，產生的答案要和 repo 裡的逐位元相同，評分器的測試也會跑一遍。讓模型作答的部分只支援 macOS，在作者的電腦上測。
- **每次作答都留著。** 程式、花費、評分結果都在 `runs/`，可以自己重新評分。
- **做得不夠好的地方也寫出來。** 作答前會請模型實際試一次能不能偷看答案；7 次檢查當下都沒有完整通過，不是模型拒絕執行，就是有項目沒測到（其中一次改了判讀規則後重判才全過），細節在[開發紀錄](./docs/DEVLOG.md)與[使用說明](./docs/USAGE.md#讓模型作答)。有些條件是看過前面結果才加的，列在[完整結果](./docs/RESULTS.md)。

## 自己跑跑看

需要 Python 3.12、Go 1.27、Docker 與 `jq`。評分不會呼叫 AI，不用花錢。在 Apple 晶片的 Mac 與 ARM 的 Linux 上測過。

**1. 下載專案和 PHP 映像檔**

```sh
git clone https://github.com/linhn0617/php-to-go-eval
cd php-to-go-eval
docker pull php:8.4.29-cli-alpine@sha256:c9d55046ede7de592a7af08e95bad3d634c9872042ecc4dfc6c86309dc7a3f0e
```

**2. 拿一份 AI 寫的答案來評分**

```sh
jq -r .solution runs/03-size-to-bytes__no_cases_with_checklist__haiku__1.json > /tmp/solution.go
python3 grade.py 03-size-to-bytes /tmp/solution.go
```

**3. 看它錯在哪**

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

想讓模型重新作答、重跑標準答案或跑測試，見[使用說明](./docs/USAGE.md)。

## 有哪些題目？

| 題目 | 來自 | 容易改錯的地方 |
|---|---|---|
| `01-compare-rules` | CodeIgniter 4 | 數字字串怎麼比大小 |
| `02-date-to-excel` | PhpSpreadsheet | Excel 把 1900 年當成閏年 |
| `03-size-to-bytes` | yiisoft/strings | 什麼樣的字串算數字 |
| `04-truncate` | nette/utils | 算字數而不是位元組、哪些字元算空白 |
| `05-query-parse` | guzzle/psr7 | 缺值與空字串不同、數字鍵會變整數 |
| `06-array-merge` | yiisoft/arrays | 陣列有順序，也有自動編號 |
| `07-format-time` | symfony/console | 整數和浮點數混用 |
| `08-header-split` | symfony/http-foundation | Go 的正規表示式少了 PHP 用到的語法 |
| `09-parse-path` | yiisoft/strings | 跳脫字元與位元組位置 |
| `10-fraction-format` | PhpSpreadsheet | 浮點數轉字串與四捨五入 |

Sonnet 在這 10 題全對，量不出極限，所以又加了 3 題（公開 190 筆、隱藏 116 筆案例），其中第 11、13 題的程式長很多。**目前只有小規模試跑**：Sonnet 每題作答 3 次，共 9 次，4 次通過、5 次未通過。未通過的都是公開案例全過、只敗在一筆隱藏案例，而且都和很大的整數有關（[開發紀錄](./docs/DEVLOG.md)第 18 段）。上面的結果不包含它們：

| 題目 | 來自 | 容易改錯的地方 |
|---|---|---|
| `11-yaml-inline` | symfony/yaml | 近一千行的解析器，值的型別靠寫法判斷，錯誤訊息也要一致 |
| `12-multisort` | yiisoft/arrays | PHP 內建排序怎麼比較不同型別的值 |
| `13-number-format` | PhpSpreadsheet | 照 Excel 的格式印數字，好幾步互相影響 |

這幾次失敗都和大整數有關，所以再加 2 題，考日期時區與文字解析（公開 287 筆、隱藏 78 筆案例，都沒有用到大整數）。同樣是 Sonnet 每題作答 3 次：`.env` 解析 3 次全過；cron 排程 3 次都沒過，而且公開案例都全過。3 次都錯在同一件事：日光節約結束那天，同一個時間會出現兩次，往前找時漏掉一次（[開發紀錄](./docs/DEVLOG.md)第 20 段）。一樣是小規模試跑，不算進上面的結果：

| 題目 | 來自 | 容易改錯的地方 |
|---|---|---|
| `14-cron-run-dates` | dragonmantank/cron-expression | 日光節約切換時，不存在或出現兩次的時間怎麼算 |
| `15-dotenv-parse` | symfony/dotenv | 引號、跳脫字元與變數展開互相影響，錯誤訊息要指出位置 |

## 它不能告訴你什麼？

- **不代表整個系統搬得過去。** 題目都是獨立的小函式，沒有資料庫、框架或歷史資料。
- **「和原本一樣」不等於「正確」。** 原本的怪行為也要照抄，這是搬移舊系統時常見的要求。
- **AI 可能看過這些程式。** 題目來自知名開源專案，隱藏案例能減輕這個影響，不能排除。

## 想看更多

- [完整結果與已知限制](./docs/RESULTS.md)
- [使用說明](./docs/USAGE.md)：檔案放在哪、怎麼評分、怎麼讓模型作答、環境怎麼隔離
- [設計理由](./DESIGN.md)：為什麼這樣選題、這樣判定
- [開發紀錄](./docs/DEVLOG.md)：每一步做了什麼、為什麼、不能推論到什麼

## 授權

[MIT](./LICENSE)，適用於作者自己寫的部分。PHP 節錄，以及取自上游測試的公開案例與期望值（在 `tasks/` 與 `oracle/upstream_assertions.json`），屬於各自的上游專案（MIT 或 BSD-3），授權見每題的 `LICENSE`，出處見 `source.json`；`references/` 與 `runs/` 裡的 Go 是照著這些函式改寫的，使用時也要遵守上游授權。
