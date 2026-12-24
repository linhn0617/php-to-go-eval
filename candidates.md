# PHP 轉 Go 評估集：候選題清單

查證日期 2026-12-24。行號、案例數、授權皆取自下列固定 commit 的檔案；行號不含 docblock。案例數是從資料表或斷言數點出來的，沒有執行任何 PHP。「Go 版本」欄的「未查證」表示沒做過有效搜尋確認。

## 推薦第一批 10 題

| 順序 | 難度 | 函式 | repo | 主要的坑 | 案例 |
|---|---|---|---|---|---|
| 1 | 易 | greater_than / less_than（含 _equal_to）、in_list（#1） | codeigniter4/CodeIgniter4 | 鬆散比較：數字字串之間用 `>`、`<`；非字串輸入先轉字串；null | 48（9+10+10+10+9） |
| 2 | 易 | Date::formattedPHPToExcel（#2） | PHPOffice/PhpSpreadsheet | 日期換算；字串切片取世紀；bool 參與加法；float | 11 |
| 3 | 中 | NumericHelper::convertHumanReadableSizeToBytes（#3） | yiisoft/strings | `is_numeric`；float 轉 int 截斷；大整數；例外改 error | 54（43 正常＋11 例外） |
| 4 | 中 | Strings::truncate（#4） | nette/utils | 位元組對字元；lookahead（RE2 不支援）；`u` 修飾詞 | 37 個斷言 |
| 5 | 中 | Query::parse（#5） | guzzle/psr7 | null、空字串、缺鍵三者不同；值有時是字串有時是陣列；PHP 陣列鍵把 `"1"` 轉成 int；urldecode 與 rawurldecode | 18（資料表）＋數個單測 |
| 6 | 中 | ArrayHelper::merge（doMerge）（#6） | yiisoft/arrays | 陣列同時是 list 與有序 map；int 鍵附加、string 鍵覆蓋；`isset` 對 null 回 false | 約 9 組（4 個單測＋5 個參數化） |
| 7 | 中 | Helper::formatTime（#7） | symfony/console | int|float 聯合型別；`(int)` 截斷與 `floor`；除法結果轉字串；陣列 `unset` 與反轉順序 | 28 |
| 8 | 難 | HeaderUtils::split（含 groupParts、unquote）（#8） | symfony/http-foundation | PCRE 佔有量詞 `++`、`*+` 與 lookahead；遞迴回傳不定深度陣列；空字串被丟掉 | 30 |
| 9 | 難 | StringHelper::parsePath（#9） | yiisoft/strings | lookbehind 與原子群組；`strlen`、offset 以位元組計；`str_replace` 陣列版依序取代 | 32＋3 個例外 |
| 10 | 難 | FractionFormatter::format（含 closestFraction）（#10） | PHPOffice/PhpSpreadsheet | float 嵌入字串；`round`；`(int) min(PHP_INT_MAX, 10**n-1)`（int 次方溢位會變 float）；`preg_replace` | 42 |

涵蓋的坑類別：鬆散比較與型別轉換（1、3）、日期（2）、例外對 error（3）、字串位元組與字元（4、9）、PCRE 對 RE2（4、8、9）、null／空值／缺鍵（5）、有序 map 與 list（5、6）、float 轉字串與 round（7、10）。

## 全部 20 個候選

| # | 函式 | repo | 授權 | 行數 | 案例 | 適合度 |
|---|---|---|---|---|---|---|
| 1 | greater_than / less_than（含 _equal_to）、in_list | codeigniter4/CodeIgniter4 | MIT | 約 42 | 48（9+10+10+10+9） | 高 |
| 2 | Date::formattedPHPToExcel | PHPOffice/PhpSpreadsheet | MIT | 35 | 11 | 高 |
| 3 | NumericHelper::convertHumanReadableSizeToBytes | yiisoft/strings | BSD-3 | 27＋單位常數表 | 54（43 正常＋11 例外） | 高 |
| 4 | Strings::truncate | nette/utils | BSD-3（雙授權 BSD/GPL，取 BSD） | 17＋輔助約 25 | 37 個斷言 | 高 |
| 5 | Query::parse | guzzle/psr7 | MIT | 42 | 18（資料表）＋數個單測 | 高 |
| 6 | ArrayHelper::merge（doMerge） | yiisoft/arrays | BSD-3 | 約 31 | 約 9 組（4 個單測＋5 個參數化） | 高 |
| 7 | Helper::formatTime | symfony/console | MIT | 41 | 28 | 高 |
| 8 | HeaderUtils::split（含 groupParts、unquote） | symfony/http-foundation | MIT | 約 80 | 30 | 高 |
| 9 | StringHelper::parsePath | yiisoft/strings | BSD-3 | 68 | 32＋3 個例外 | 高 |
| 10 | FractionFormatter::format（含 closestFraction） | PHPOffice/PhpSpreadsheet | MIT | 約 100 | 42 | 高 |
| 11 | Text::parseFileSize | cakephp/cakephp | MIT | 30 | 17＋1 例外 | 高 |
| 12 | Arrays::mergeTree | nette/utils | BSD-3（雙授權 BSD/GPL，取 BSD） | 11 | 約 14 個斷言 | 中 |
| 13 | ArraySorter::multisort | yiisoft/arrays | BSD-3 | 46 | 約 29 個斷言 | 中 |
| 14 | WildcardPattern::match | yiisoft/strings | BSD-3 | 約 90 | 54＋約 10 | 高 |
| 15 | IpUtils::checkIp4 | symfony/http-foundation | MIT | 約 58 | 28＋3 | 中 |
| 16 | IpUtils::anonymize | symfony/http-foundation | MIT | 52 | 40（22+18）＋4 例外 | 中 |
| 17 | BitWise::BITLSHIFT / BITRSHIFT / BITAND | PHPOffice/PhpSpreadsheet | MIT | 約 120 | 73（24+25+24） | 中 |
| 18 | PasswordHasher::defaultHashPassword | PHPOffice/PhpSpreadsheet | MIT | 約 16（含 public 入口約 40） | 14（含其他演算法，需篩） | 中 |
| 19 | TimeRange::containsTime / overlaps | spatie/opening-hours | MIT | 約 30＋Time 類別約 60 | 約 26 個斷言 | 中 |
| 20 | Coordinate::columnIndexFromString / stringFromColumnIndex | PHPOffice/PhpSpreadsheet | MIT | 約 90 | 約 37（12+16+9 無效字串） | 低 |

## 固定版本

| repo | commit SHA | LICENSE |
|---|---|---|
| codeigniter4/CodeIgniter4 | `701cf7ba10b06639d323678ab1fb71d1c8e9b914` | [MIT](https://github.com/codeigniter4/CodeIgniter4/blob/701cf7ba10b06639d323678ab1fb71d1c8e9b914/LICENSE) |
| cakephp/cakephp | `cbf9fe5e66ffeb0201aaae62c9760caf1d8405ce` | [MIT](https://github.com/cakephp/cakephp/blob/cbf9fe5e66ffeb0201aaae62c9760caf1d8405ce/LICENSE) |
| nette/utils | `a3f9e75b5f669d6fa509343d14b450a66212c7a6` | [BSD-3（雙授權 BSD/GPL，取 BSD）](https://github.com/nette/utils/blob/a3f9e75b5f669d6fa509343d14b450a66212c7a6/license.md) |
| yiisoft/strings | `c0c1362e16c178fcd4ee0d48cc8b8039dce99f37` | [BSD-3](https://github.com/yiisoft/strings/blob/c0c1362e16c178fcd4ee0d48cc8b8039dce99f37/LICENSE.md) |
| yiisoft/arrays | `5856bd14bdf408df21112666c2ff3b3e72a64086` | [BSD-3](https://github.com/yiisoft/arrays/blob/5856bd14bdf408df21112666c2ff3b3e72a64086/LICENSE.md) |
| guzzle/psr7 | `4243ec33b3f2f0e967d1f677e22ac92803a6007e` | [MIT](https://github.com/guzzle/psr7/blob/4243ec33b3f2f0e967d1f677e22ac92803a6007e/LICENSE) |
| symfony/console | `ca9e455dab4dfbce4145917a602ac94630fecea8` | [MIT](https://github.com/symfony/console/blob/ca9e455dab4dfbce4145917a602ac94630fecea8/LICENSE) |
| symfony/http-foundation | `7c90173051051338c49bc6bfb900b3862f6c1a6f` | [MIT](https://github.com/symfony/http-foundation/blob/7c90173051051338c49bc6bfb900b3862f6c1a6f/LICENSE) |
| PHPOffice/PhpSpreadsheet | `def352a2654012f85e79c0a77fef1a76d5988a16` | [MIT](https://github.com/PHPOffice/PhpSpreadsheet/blob/def352a2654012f85e79c0a77fef1a76d5988a16/LICENSE) |
| spatie/opening-hours | `4ccc200f885480a46619061249228e1ab3114eae` | [MIT](https://github.com/spatie/opening-hours/blob/4ccc200f885480a46619061249228e1ab3114eae/LICENSE.md) |

## 每題說明

### 1. greater_than / less_than（含 _equal_to）、in_list（適合度：高，難度：易）

- 原始碼：[Rules.php L83-104](https://github.com/codeigniter4/CodeIgniter4/blob/701cf7ba10b06639d323678ab1fb71d1c8e9b914/system/Validation/Rules.php#L83-L104)、[Rules.php L140-149](https://github.com/codeigniter4/CodeIgniter4/blob/701cf7ba10b06639d323678ab1fb71d1c8e9b914/system/Validation/Rules.php#L140-L149)、[Rules.php L225-246](https://github.com/codeigniter4/CodeIgniter4/blob/701cf7ba10b06639d323678ab1fb71d1c8e9b914/system/Validation/Rules.php#L225-L246)
- 測試：[RulesTest.php L599-737](https://github.com/codeigniter4/CodeIgniter4/blob/701cf7ba10b06639d323678ab1fb71d1c8e9b914/tests/system/Validation/RulesTest.php#L599-L737)
- 坑：鬆散比較：數字字串之間用 `>`、`<`；非字串輸入先轉字串；null
- 為什麼難：`"10.0" > "10"` 要按數值比，不是字串比；`"10a"`、`" 1"`、`"1e1"` 是否算數字要照 PHP 的 `is_numeric`。
- Go 版本：未查證
- 判斷：自足、資料表現成。注意測試是經 validation 流程執行，null 案例直接呼叫函式是否同結果未查證。

### 2. Date::formattedPHPToExcel（適合度：高，難度：易）

- 原始碼：[Date.php L333-367](https://github.com/PHPOffice/PhpSpreadsheet/blob/def352a2654012f85e79c0a77fef1a76d5988a16/src/PhpSpreadsheet/Shared/Date.php#L333-L367)
- 測試：[DateTest.php L124-135](https://github.com/PHPOffice/PhpSpreadsheet/blob/def352a2654012f85e79c0a77fef1a76d5988a16/tests/PhpSpreadsheetTests/Shared/DateTest.php#L124-L135)、[FormattedPHPToExcel1900.php](https://github.com/PHPOffice/PhpSpreadsheet/blob/def352a2654012f85e79c0a77fef1a76d5988a16/tests/data/Shared/Date/FormattedPHPToExcel1900.php)
- 坑：日期換算；字串切片取世紀；bool 參與加法；float
- 為什麼難：Excel 把 1900 當閏年；`substr((string)$year,...)`；`$excel1900isLeapYear` 是 bool 直接相加。用 Go 的 `time` 套件直覺重寫會差一天。
- Go 版本：excelize 有功能相近的 `timeToExcelTime`（date.go），非移植；演算法不同
- 判斷：短、輸入輸出乾淨。要把預設曆法（1900）寫進題目說明。

### 3. NumericHelper::convertHumanReadableSizeToBytes（適合度：高，難度：中）

- 原始碼：[NumericHelper.php L140-166](https://github.com/yiisoft/strings/blob/c0c1362e16c178fcd4ee0d48cc8b8039dce99f37/src/NumericHelper.php#L140-L166)
- 測試：[NumericHelperTest.php L93-174](https://github.com/yiisoft/strings/blob/c0c1362e16c178fcd4ee0d48cc8b8039dce99f37/tests/NumericHelperTest.php#L93-L174)
- 坑：`is_numeric`；float 轉 int 截斷；大整數；例外改 error
- 為什麼難：`"1.1G"` 要得 1181116006（截斷不是四捨五入）；`substr` 取後綴再查表的順序影響 `KB` 與 `KiB`；最大到 int64 上限字串。
- Go 版本：未查證（各語言都有類似 humanize 函式庫，行為不同）
- 判斷：案例多、邊界清楚。需附上單位常數表。

### 4. Strings::truncate（適合度：高，難度：中）

- 原始碼：[Strings.php L260-276](https://github.com/nette/utils/blob/a3f9e75b5f669d6fa509343d14b450a66212c7a6/src/Utils/Strings.php#L260-L276)、[Strings.php L393-400](https://github.com/nette/utils/blob/a3f9e75b5f669d6fa509343d14b450a66212c7a6/src/Utils/Strings.php#L393-L400)、[Strings.php L114-128](https://github.com/nette/utils/blob/a3f9e75b5f669d6fa509343d14b450a66212c7a6/src/Utils/Strings.php#L114-L128)
- 測試：[Strings.truncate().phpt](https://github.com/nette/utils/blob/a3f9e75b5f669d6fa509343d14b450a66212c7a6/tests/Utils/Strings.truncate%28%29.phpt)
- 坑：位元組對字元；lookahead（RE2 不支援）；`u` 修飾詞
- 為什麼難：長度以字元計；`^.{1,N}(?=[\s\x00-/:-@\[-`{-~])` 的 lookahead 要改寫；N 很大時 RE2 的重複次數上限（1000）也會踩到。
- Go 版本：未查證
- 判斷：實務常見。測試是 Nette Tester（.phpt），不是 PHPUnit，要另寫抽取。輔助函式 `match` 在同檔 557 行起。

### 5. Query::parse（適合度：高，難度：中）

- 原始碼：[Query.php L24-65](https://github.com/guzzle/psr7/blob/4243ec33b3f2f0e967d1f677e22ac92803a6007e/src/Query.php#L24-L65)
- 測試：[QueryTest.php L12-102](https://github.com/guzzle/psr7/blob/4243ec33b3f2f0e967d1f677e22ac92803a6007e/tests/QueryTest.php#L12-L102)
- 坑：null、空字串、缺鍵三者不同；值有時是字串有時是陣列；PHP 陣列鍵把 `"1"` 轉成 int；urldecode 與 rawurldecode
- 為什麼難：Go 的 `url.ParseQuery` 看起來可直接用，但會把 `q` 與 `q=` 視為相同、遇壞的 `%` 會報錯，行為不同。
- Go 版本：未查證；標準庫 `net/url` 是「看似等價」的陷阱
- 判斷：很貼近 API 遷移。回傳型別要在題目規定（例如 `map[string]any`）。

### 6. ArrayHelper::merge（doMerge）（適合度：高，難度：中）

- 原始碼：[ArrayHelper.php L157-160](https://github.com/yiisoft/arrays/blob/5856bd14bdf408df21112666c2ff3b3e72a64086/src/ArrayHelper.php#L157-L160)、[ArrayHelper.php L1397-1423](https://github.com/yiisoft/arrays/blob/5856bd14bdf408df21112666c2ff3b3e72a64086/src/ArrayHelper.php#L1397-L1423)
- 測試：[MergeTest.php L13-245](https://github.com/yiisoft/arrays/blob/5856bd14bdf408df21112666c2ff3b3e72a64086/tests/ArrayHelper/MergeTest.php#L13-L245)
- 坑：陣列同時是 list 與有序 map；int 鍵附加、string 鍵覆蓋；`isset` 對 null 回 false
- 為什麼難：Go 必須自己選資料結構保存插入順序與鍵型別；`$result[] =` 的下一個索引是「最大 int 鍵＋1」。
- Go 版本：未查證
- 判斷：案例少但結構深。建議自行補案例並用原 PHP 產生期望值。

### 7. Helper::formatTime（適合度：高，難度：中）

- 原始碼：[Helper.php L139-179](https://github.com/symfony/console/blob/ca9e455dab4dfbce4145917a602ac94630fecea8/Helper/Helper.php#L139-L179)
- 測試：[HelperTest.php L22-54](https://github.com/symfony/console/blob/ca9e455dab4dfbce4145917a602ac94630fecea8/Tests/Helper/HelperTest.php#L22-L54)、[HelperTest.php L97-100](https://github.com/symfony/console/blob/ca9e455dab4dfbce4145917a602ac94630fecea8/Tests/Helper/HelperTest.php#L97-L100)
- 坑：int|float 聯合型別；`(int)` 截斷與 `floor`；除法結果轉字串；陣列 `unset` 與反轉順序
- 為什麼難：`$ms / $format[0]` 可能是 int 也可能是 float，串接時的輸出格式不同；精度參數靠刪除稀疏陣列的舊索引實作。
- Go 版本：未查證
- 判斷：資料表直接可用。同檔 `formatMemory` 在此測試目錄未找到測試，不收。

### 8. HeaderUtils::split（含 groupParts、unquote）（適合度：高，難度：難）

- 原始碼：[HeaderUtils.php L45-78](https://github.com/symfony/http-foundation/blob/7c90173051051338c49bc6bfb900b3862f6c1a6f/HeaderUtils.php#L45-L78)、[HeaderUtils.php L153-156](https://github.com/symfony/http-foundation/blob/7c90173051051338c49bc6bfb900b3862f6c1a6f/HeaderUtils.php#L153-L156)、[HeaderUtils.php L287-328](https://github.com/symfony/http-foundation/blob/7c90173051051338c49bc6bfb900b3862f6c1a6f/HeaderUtils.php#L287-L328)
- 測試：[HeaderUtilsTest.php L21-65](https://github.com/symfony/http-foundation/blob/7c90173051051338c49bc6bfb900b3862f6c1a6f/Tests/HeaderUtilsTest.php#L21-L65)
- 坑：PCRE 佔有量詞 `++`、`*+` 與 lookahead；遞迴回傳不定深度陣列；空字串被丟掉
- 為什麼難：regex 無法照搬到 RE2，多半要改寫成手刻掃描器；引號、跳脫、空白的邊界很細。
- Go 版本：未查證（Go 有解析 header 的函式庫，語意不同）
- 判斷：很好的鑑別題。回傳是巢狀深度隨分隔符數變化，題目要固定型別。

### 9. StringHelper::parsePath（適合度：高，難度：難）

- 原始碼：[StringHelper.php L549-616](https://github.com/yiisoft/strings/blob/c0c1362e16c178fcd4ee0d48cc8b8039dce99f37/src/StringHelper.php#L549-L616)
- 測試：[StringHelperTest.php L435-515](https://github.com/yiisoft/strings/blob/c0c1362e16c178fcd4ee0d48cc8b8039dce99f37/tests/StringHelperTest.php#L435-L515)
- 坑：lookbehind 與原子群組；`strlen`、offset 以位元組計；`str_replace` 陣列版依序取代
- 為什麼難：`(?<!\\)((?>\\\\)*)\.` 在 Go 要改成逐位元組掃描；依序取代與 `strings.NewReplacer` 的單次掃描不一定相同。
- Go 版本：未查證
- 判斷：自足、資料表完整。

### 10. FractionFormatter::format（含 closestFraction）（適合度：高，難度：難）

- 原始碼：[FractionFormatter.php L8-104](https://github.com/PHPOffice/PhpSpreadsheet/blob/def352a2654012f85e79c0a77fef1a76d5988a16/src/PhpSpreadsheet/Style/NumberFormat/FractionFormatter.php#L8-L104)、[BaseFormatter.php L9-13](https://github.com/PHPOffice/PhpSpreadsheet/blob/def352a2654012f85e79c0a77fef1a76d5988a16/src/PhpSpreadsheet/Style/NumberFormat/BaseFormatter.php#L9-L13)
- 測試：[NumberFormatTest.php L51-61](https://github.com/PHPOffice/PhpSpreadsheet/blob/def352a2654012f85e79c0a77fef1a76d5988a16/tests/PhpSpreadsheetTests/Style/NumberFormatTest.php#L51-L61)、[NumberFormatFractions.php](https://github.com/PHPOffice/PhpSpreadsheet/blob/def352a2654012f85e79c0a77fef1a76d5988a16/tests/data/Style/NumberFormatFractions.php)
- 坑：float 嵌入字串；`round`；`(int) min(PHP_INT_MAX, 10**n-1)`（int 次方溢位會變 float）；`preg_replace`
- 為什麼難：大數的 `{$integerPart}` 在 PHP 可能印成科學記號；連分數逼近的浮點誤差要一致。
- Go 版本：excelize 有自己的分數格式實作（未查證細節）；非本函式移植
- 判斷：測試走 `NumberFormat::toFormattedString`，非直接呼叫；哪些案例能直接餵給 `format()` 尚未逐筆確認，入題前要篩。

### 11. Text::parseFileSize（適合度：高，難度：易）

- 原始碼：[Text.php L1026-1055](https://github.com/cakephp/cakephp/blob/cbf9fe5e66ffeb0201aaae62c9760caf1d8405ce/src/Utility/Text.php#L1026-L1055)
- 測試：[TextTest.php L1610-1649](https://github.com/cakephp/cakephp/blob/cbf9fe5e66ffeb0201aaae62c9760caf1d8405ce/tests/TestCase/Utility/TextTest.php#L1610-L1649)
- 坑：`ctype_digit`；`(float)` 轉型；`mixed` 預設值；例外
- 為什麼難：預設值 `false` 代表「丟例外」，Go 要重新設計簽名。
- Go 版本：未查證
- 判斷：簡單層備胎；與第 3 題性質重疊。

### 12. Arrays::mergeTree（適合度：中，難度：易）

- 原始碼：[Arrays.php L82-92](https://github.com/nette/utils/blob/a3f9e75b5f669d6fa509343d14b450a66212c7a6/src/Utils/Arrays.php#L82-L92)
- 測試：[Arrays.mergeTree().phpt](https://github.com/nette/utils/blob/a3f9e75b5f669d6fa509343d14b450a66212c7a6/tests/Utils/Arrays.mergeTree%28%29.phpt)
- 坑：陣列 `+` 是左邊優先；遞迴
- 為什麼難：方向與一般「後者覆蓋」相反。
- Go 版本：未查證
- 判斷：很短，可當入門題；函式本體不到 30 行，需與輔助合併才符合行數下限。

### 13. ArraySorter::multisort（適合度：中，難度：難）

- 原始碼：[ArraySorter.php L60-105](https://github.com/yiisoft/arrays/blob/5856bd14bdf408df21112666c2ff3b3e72a64086/src/ArraySorter.php#L60-L105)
- 測試：[ArraySorterTest.php L21-186](https://github.com/yiisoft/arrays/blob/5856bd14bdf408df21112666c2ff3b3e72a64086/tests/ArraySorterTest.php#L21-L186)
- 坑：排序穩定性（顯式 tie-breaker）；`SORT_REGULAR`/`STRING`/`NATURAL`/`FLAG_CASE`
- 為什麼難：`array_multisort` 與各旗標在 Go 要全部自己實作。
- Go 版本：未查證
- 判斷：唯一直接考排序穩定性的題；依賴 `ArrayHelper::getColumn`，需內嵌。

### 14. WildcardPattern::match（適合度：高，難度：中）

- 原始碼：[WildcardPattern.php L39-148](https://github.com/yiisoft/strings/blob/c0c1362e16c178fcd4ee0d48cc8b8039dce99f37/src/WildcardPattern.php#L39-L148)
- 測試：[WildcardPatternTest.php L18-171](https://github.com/yiisoft/strings/blob/c0c1362e16c178fcd4ee0d48cc8b8039dce99f37/tests/WildcardPatternTest.php#L18-L171)
- 坑：PCRE 旗標 `us`、`i`；`preg_quote`；`strtr` 最長鍵優先
- 為什麼難：跳脫序列的替換表很容易寫錯；`path.Match` 語意不同。
- Go 版本：未查證；`path.Match`、各種 glob 庫是近似品
- 判斷：強的備胎；Go 模型可能直接套 glob 庫而失敗，鑑別度好。

### 15. IpUtils::checkIp4（適合度：中，難度：中）

- 原始碼：[IpUtils.php L129-164](https://github.com/symfony/http-foundation/blob/7c90173051051338c49bc6bfb900b3862f6c1a6f/IpUtils.php#L129-L164)、[IpUtils.php L335-357](https://github.com/symfony/http-foundation/blob/7c90173051051338c49bc6bfb900b3862f6c1a6f/IpUtils.php#L335-L357)
- 測試：[IpUtilsTest.php L37-74](https://github.com/symfony/http-foundation/blob/7c90173051051338c49bc6bfb900b3862f6c1a6f/Tests/IpUtilsTest.php#L37-L74)、[IpUtilsTest.php L241-253](https://github.com/symfony/http-foundation/blob/7c90173051051338c49bc6bfb900b3862f6c1a6f/Tests/IpUtilsTest.php#L241-L253)
- 坑：`ip2long`、`ctype_digit`、`-1 << n` 與 int 寬度
- 為什麼難：Go 用 `uint32` 移位的結果與 PHP 64 位 int 要對齊。
- Go 版本：Go 標準庫 `net/netip` 可做 CIDR 比對，接受範圍不同
- 判斷：模型很可能直接用標準庫，適合測「看似等價」。快取可移除。

### 16. IpUtils::anonymize（適合度：中，難度：中）

- 原始碼：[IpUtils.php L246-297](https://github.com/symfony/http-foundation/blob/7c90173051051338c49bc6bfb900b3862f6c1a6f/IpUtils.php#L246-L297)
- 測試：[IpUtilsTest.php L145-238](https://github.com/symfony/http-foundation/blob/7c90173051051338c49bc6bfb900b3862f6c1a6f/Tests/IpUtilsTest.php#L145-L238)
- 坑：`inet_pton`/`inet_ntop` 輸出格式；位元組字串做 `&`
- 為什麼難：Go 的 `net.IP.String()` 對 IPv4-mapped 位址會印成 IPv4。
- Go 版本：Go 有多個 IP 匿名化函式庫（未查證）
- 判斷：好題，但考的偏網路格式。

### 17. BitWise::BITLSHIFT / BITRSHIFT / BITAND（適合度：中，難度：中）

- 原始碼：[BitWise.php L39-55](https://github.com/PHPOffice/PhpSpreadsheet/blob/def352a2654012f85e79c0a77fef1a76d5988a16/src/PhpSpreadsheet/Calculation/Engineering/BitWise.php#L39-L55)、[BitWise.php L137-232](https://github.com/PHPOffice/PhpSpreadsheet/blob/def352a2654012f85e79c0a77fef1a76d5988a16/src/PhpSpreadsheet/Calculation/Engineering/BitWise.php#L137-L232)
- 測試：[BITLSHIFT.php](https://github.com/PHPOffice/PhpSpreadsheet/blob/def352a2654012f85e79c0a77fef1a76d5988a16/tests/data/Calculation/Engineering/BITLSHIFT.php)、[BITRSHIFT.php](https://github.com/PHPOffice/PhpSpreadsheet/blob/def352a2654012f85e79c0a77fef1a76d5988a16/tests/data/Calculation/Engineering/BITRSHIFT.php)、[BITAND.php](https://github.com/PHPOffice/PhpSpreadsheet/blob/def352a2654012f85e79c0a77fef1a76d5988a16/tests/data/Calculation/Engineering/BITAND.php)
- 坑：null/bool/數字字串強制轉數字；float 與 int 的邊界（2^48）；錯誤以字串回傳
- 為什麼難：回傳型別是 float 或錯誤字串。
- Go 版本：excelize 有 Excel 的 BIT 函式（非移植；未查證）
- 判斷：可裁掉陣列參數分支；領域偏 Excel。

### 18. PasswordHasher::defaultHashPassword（適合度：中，難度：中）

- 原始碼：[PasswordHasher.php L55-70](https://github.com/PHPOffice/PhpSpreadsheet/blob/def352a2654012f85e79c0a77fef1a76d5988a16/src/PhpSpreadsheet/Shared/PasswordHasher.php#L55-L70)
- 測試：[PasswordHasherTest.php](https://github.com/PHPOffice/PhpSpreadsheet/blob/def352a2654012f85e79c0a77fef1a76d5988a16/tests/PhpSpreadsheetTests/Shared/PasswordHasherTest.php)、[PasswordHashes.php](https://github.com/PHPOffice/PhpSpreadsheet/blob/def352a2654012f85e79c0a77fef1a76d5988a16/tests/data/Shared/PasswordHashes.php)
- 坑：位元組走訪；位元遮罩；`dechex` 不補零
- 為什麼難：`%04X` 之類的直覺格式化會多補零。
- Go 版本：excelize 有工作表密碼雜湊（未查證）
- 判斷：偏短。只取預設演算法時案例數更少。

### 19. TimeRange::containsTime / overlaps（適合度：中，難度：中）

- 原始碼：[TimeRange.php L113-141](https://github.com/spatie/opening-hours/blob/4ccc200f885480a46619061249228e1ab3114eae/src/TimeRange.php#L113-L141)
- 測試：[TimeRangeTest.php L72-114](https://github.com/spatie/opening-hours/blob/4ccc200f885480a46619061249228e1ab3114eae/tests/TimeRangeTest.php#L72-L114)
- 坑：跨午夜時段；左閉右開
- 為什麼難：`overlaps` 的現行語意（只看對方端點）要照抄，不能「修好」。
- Go 版本：未查證
- 判斷：測「保留原行為」很好；需附 `src/Time.php`。

### 20. Coordinate::columnIndexFromString / stringFromColumnIndex（適合度：低，難度：易）

- 原始碼：[Coordinate.php L396-489](https://github.com/PHPOffice/PhpSpreadsheet/blob/def352a2654012f85e79c0a77fef1a76d5988a16/src/PhpSpreadsheet/Cell/Coordinate.php#L396-L489)
- 測試：[CoordinateTest.php L16-82](https://github.com/PHPOffice/PhpSpreadsheet/blob/def352a2654012f85e79c0a77fef1a76d5988a16/tests/PhpSpreadsheetTests/Cell/CoordinateTest.php#L16-L82)、[ColumnString.php](https://github.com/PHPOffice/PhpSpreadsheet/blob/def352a2654012f85e79c0a77fef1a76d5988a16/tests/data/ColumnString.php)、[ColumnIndex.php](https://github.com/PHPOffice/PhpSpreadsheet/blob/def352a2654012f85e79c0a77fef1a76d5988a16/tests/data/ColumnIndex.php)
- 坑：byte 索引；例外改 error
- 為什麼難：低。
- Go 版本：**已知有**：qax-os/excelize 的 `ColumnNameToNumber`／`ColumnNumberToName`（lib.go，已確認）
- 判斷：模型幾乎一定背過，只適合當對照組。

## 考慮過但沒收

- composer/semver `VersionParser`：有知名 Go 版本的疑慮（未查證）。
- sqids、hashids：已確認有 sqids/sqids-go、speps/go-hashids。
- yiisoft/yii2 `matchWildcard`：與第 14 題幾乎相同。
- symfony/yaml `Inline::evaluateScalar`：254 行，超過上限。
- symfony `HeaderUtils::parseQuery`：行為依賴 `parse_str` 與 ini 設定。
- CodeIgniter `number_to_size`／`number_to_amount`：依賴框架的 `lang()` 與 intl `NumberFormatter`。
- CakePHP `Hash::sort`：123 行且依賴同類別多個方法；`Hash::flatten`/`expand`（Hash.php 701-767）可當備胎，測試是少量內嵌斷言。
- Respect/Validation CNPJ：GitHub 搜尋顯示已有多個 Go CNPJ 函式庫（如 paemuri/brdoc），模型很可能背過。

## 缺口與設計時要處理的事

- 整數溢位轉浮點：沒有找到以此為主的好題（第 3、10 題只沾到邊，且是否有案例真的觸發未查證）。建議自行出題或補案例。
- `sprintf`／`number_format`：沒有合適候選（`formatMemory` 沒找到測試）。
- 時區：第一批沒有；`Date::excelToDateTimeObject` 有時區測試資料，但依賴全域相容模式與多個輔助，需裁切。
- 排序穩定性：只在備胎第 13 題。
- `assertEquals` 對關聯陣列不比鍵順序、型別比較也寬鬆。評測若要考順序與型別，期望值需用原 PHP 重新產生（例如輸出保序的 JSON），不能只抄測試斷言。
- 多數題的案例偏少且公開，建議每題另外補不公開的邊界案例，降低背誦與針對測試寫死的風險。
- 再散布時每題要附原 LICENSE 與版權聲明。
- Go 版本查證有限：只確認了 excelize、sqids-go、go-hashids；GitHub repo 搜尋用過約十幾組關鍵字，除 CNPJ 外都是 0 筆，搜尋詞偏窄，不能當作「沒有」。
