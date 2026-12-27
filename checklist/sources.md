# 出處

查閱日期 2026-12-24。PHP 依手冊內文（未採用使用者留言）。「兩端」指 PHP 8.4.29（固定 digest 的 cli-alpine 容器、無網路、無 php.ini）與 go1.27.5 darwin/arm64（僅標準庫）都實跑過；「Go 由作者、PHP 由獨立驗收實跑」的條目，PHP 端由另一位沒參與撰寫、也不知道題目的驗收者在同一個 PHP 8.4.29 容器實跑。「8.0 起」「8.2 起」「8.5 起」「8.6 起」這類版本分界只對照文件，沒有實跑其他版本。
`php/X` 指 https://www.php.net/manual/en/X.php ；`pkg/X` 指 https://pkg.go.dev/X ；spec 指 https://go.dev/ref/spec

| 條 | PHP 出處 | Go 出處 | 實跑 |
|---|---|---|---|
| 1 | php/language.operators.comparison 、php/function.in-array 、php/migration80.incompatible | spec（Comparison operators） | Go 由作者、PHP 由獨立驗收實跑 |
| 2 | php/language.types.boolean 、php/function.empty | spec（if 條件須為布林；The zero value） | Go 由作者、PHP 由獨立驗收實跑 |
| 3 | php/features.persistent-connections（Web Requests）、php/language.variables.scope | https://go.dev/ref/mem 、pkg/net/http | 兩端（PHP 以內建 `php -S` 同一行程連打三次確認歸零；PHP-FPM 未實跑，依文件與一般行為。Go 以 goroutine 與 -race 模擬，未架伺服器） |
| 4 | php/function.isset 、php/function.array-key-exists | spec（Index expressions）、pkg/encoding/json（RawMessage） | 兩端 |
| 5 | php/function.strpos | pkg/strings | 兩端 |
| 6 | php/language.oop5.references 、php/language.oop5.cloning | spec（Representation of values、Calls） | 兩端 |
| 7 | php/language.types.array（Array Copying） | spec（Representation of values、For statements）、pkg/slices 、pkg/maps | Go 由作者、PHP 由獨立驗收實跑 |
| 8 | php/language.types.array | spec（For statements：map 走訪順序） | Go 由作者、PHP 由獨立驗收實跑 |
| 9 | php/function.json-encode | pkg/encoding/json | 兩端 |
| 10 | php/function.json-decode | pkg/encoding/json | 兩端 |
| 11 | php/language.types.numeric-strings 、php/language.types.integer（From strings） 、php/function.intval | pkg/strconv | Go 由作者、PHP 由獨立驗收實跑 |
| 12 | php/language.types.string（String conversion）、php/ini.core（precision）、php/function.json-encode | pkg/fmt 、pkg/strconv 、pkg/encoding/json | 兩端（0.1 與 0.2 用變數相加） |
| 13 | php/language.types.array 、php/function.preg-match | spec（Index expressions、Run-time panics） | Go 由作者、PHP 由獨立驗收實跑（越界） |
| 14 | php/language.operators.arithmetic 、php/language.types.integer 、php/class.divisionbyzeroerror | spec（Arithmetic operators、Integer operators、Floating-point operators） | 兩端（PHP 浮點除零丟例外以實跑為準） |
| 15 | php/function.round 、php/function.number-format | pkg/math 、pkg/fmt 、pkg/strconv | 兩端 |
| 16 | php/function.strlen 、php/function.substr | spec（Index/Slice expressions、For statements） | Go 由作者、PHP 由獨立驗收實跑 |
| 17 | php/function.date-default-timezone-get 、php/function.strtotime 、php/function.date 、php/datetime.construct | pkg/time | 兩端 |
| 18 | php/language.types.integer | spec（Integer overflow）、pkg/math/bits 、pkg/math/big | 兩端 |
| 19 | php/function.strtolower 、php/function.trim | pkg/strings | Go 由作者、PHP 由獨立驗收實跑 |
| 20 | php/function.sort 、php/language.operators.comparison | pkg/sort 、pkg/slices | Go 由作者、PHP 由獨立驗收實跑 |
| 21 | php/language.types.array 、php/language.types.integer（Casting from Float） | spec（Map types） | 兩端（8.5 的 null 鍵棄用僅依文件） |
| 22 | php/function.json-encode 、php/json.constants | pkg/encoding/json | 兩端 |
| 23 | php/function.htmlspecialchars | pkg/html | 兩端（Go 無 double_encode 依文件） |
| 24 | php/reference.pcre.pattern.modifiers 、php/regexp.reference.assertions 、php/regexp.reference.back-references | pkg/regexp 、pkg/regexp/syntax | Go 由作者、PHP 由獨立驗收實跑 |
| 25 | php/function.urlencode 、php/function.rawurlencode | pkg/net/url | Go 由作者、PHP 由獨立驗收實跑 |

第 3、5、6、12、23 條（請求間狀態、strpos、物件共用、純量轉字串、HTML 跳脫）由不知道實驗題目的驗收者建議收入。

## 新版清單（`php-go-differences-v2.md`，2026-12-27）

只改第 11 條：補上「PHP 會跳過數字前面的空白」。這是看過作答結果才改的（兩次未通過都錯在這個行為），所以舊版原檔不動、繼續當原本的條件，新版另列條件 `with_checklist_v2`、`no_cases_with_checklist_v2`，交給受測者時檔名與提示詞都和舊版相同。

| 條 | PHP 出處 | Go 出處 | 實跑 |
|---|---|---|---|
| 11（新增的部分） | php/language.types.numeric-strings（前導空白的定義；8.0 起允許結尾空白） | pkg/strconv | 兩端：PHP 8.4.29 同一個容器實跑 `" 42"`、`"\t42"`、`"\n42"`、`"\r42"`、`"\v42"`、`"\f42"`、`"42 "`、`" 1.5"` 的 `(int)`、`(float)`、`is_numeric`，結果與條文相同；開頭是 NUL 或不換行空白（U+00A0）時不跳過，得 0。Go 1.27.5 的 `strconv.Atoi`、`ParseFloat` 對 `" 42"`、`"42 "`、`" 1.5"`、`"12abc"` 都回錯誤 |

例值 `" 42"`、`" 1.5"` 刻意不用任何一題的隱藏輸入。
