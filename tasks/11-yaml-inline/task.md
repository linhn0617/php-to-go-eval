# 把 `Symfony\Component\Yaml\Inline::parse` 改寫成 Go

把 `original.php` 裡的 PHP 函式改寫成 Go，寫在 `solution.go`。行為要和這段 PHP 完全一致，包括錯誤情況；原函式看起來奇怪的行為也要照抄。

- 原始碼：`original.php` 是逐字節錄，包含要改寫的 `parse` 和同一個類別裡它會用到的方法，出處是 <https://github.com/symfony/yaml/blob/fa430197397517102e6b2d70bcddf4286767b71e/Inline.php#L27-L107>、<https://github.com/symfony/yaml/blob/fa430197397517102e6b2d70bcddf4286767b71e/Inline.php#L284-L1178>。
- `dependency.php` 是它用到的三個類別，也是逐字節錄，依序是 `ParseException`、`Unescaper`、`ParserState`，出處是 <https://github.com/symfony/yaml/blob/fa430197397517102e6b2d70bcddf4286767b71e/Exception/ParseException.php#L12-L121>、<https://github.com/symfony/yaml/blob/fa430197397517102e6b2d70bcddf4286767b71e/Unescaper.php#L12-L116>、<https://github.com/symfony/yaml/blob/fa430197397517102e6b2d70bcddf4286767b71e/ParserState.php#L12-L87>。
- 授權見 `LICENSE`。
- 節錄之外，原檔還有這幾行與這個函式有關：

```php
namespace Symfony\Component\Yaml;
use Symfony\Component\Yaml\Exception\ParseException;
use Symfony\Component\Yaml\Tag\TaggedValue;
class Inline
```

- 其他類別只用到這幾項：`Parser::DEFAULT_MAX_NESTING_LEVEL` 與 `Parser::DEFAULT_MAX_ALIASES_FOR_COLLECTIONS` 都是 128；`Parser::preg_match` 只是包一層內建的 `preg_match`，PCRE 出錯時才丟例外，這裡的輸入不會遇到。


## 要實作的函式

```go
package phpport

func Parse(value string) (any, error)
```

- `value` 對應 `$value`，是合法的 UTF-8。
- 每次呼叫前，PHP 端都先執行過 `Inline::initialize(0, 0)`：不帶任何旗標，`$parsedLineNumber` 是 0。`parse` 的 `$flags`、`$references`、`$state` 都不傳，用預設值。所以 `Yaml::PARSE_*` 的各個旗標都沒有開啟。
- 看起來像日期的值，月在 1 到 12、日在 1 到 31、時分秒在正常範圍；有寫時間時，月、日、時都是兩位數；時區前面最多一個空白，小時是兩位數而且不超過 14，分鐘不超過 59。日期不一定真的存在。

## 規則

- 只改 `solution.go`。評分時只取這一個檔案，其他檔案都會換回原檔。可以在裡面新增自己的型別、函式與 import，但套件名、函式名與簽名不能變。
- 只能用 Go 標準庫（Go 1.27）。
- `public_cases.json` 是公開案例，`public_expected.json` 是原 PHP 實際執行的輸出。在這個目錄執行 `go test ./...` 就會逐筆比對。
- 評分另外有一組看不到的案例。全部案例都一致才算通過。
- 比對的基準是 PHP 8.4.29（64 位元）實際執行的結果。只比對回傳值與例外，不比對 PHP 的 warning 或 notice。
- PHP 執行時沒有載入 `php.ini`，設定都是內建的預設值；版本與幾項主要設定記在 `public_expected.json` 的 `generated_by`。
- 同一個輸入會重複呼叫多次，每次結果都要相同。
- 評分時的執行限制：每一筆案例在獨立的行程裡執行，同一個輸入連續呼叫 100 次；從啟動到 100 次全部結束合計 10 秒，使用 1 個 CPU 核心；記憶體上限分兩層，Go 的堆積（512 MiB）與整個行程（768 MiB）。超過時間或記憶體上限，那筆案例就不算通過。

## PHP 值在 Go 的表示法

各題共用同一份對照表，這一題不一定每一列都用得到。

| PHP | Go |
|---|---|
| `null` | `nil` |
| `bool` | `bool` |
| `int` | `int64` |
| `float` | `float64` |
| `string` | `string`，內容是相同的位元組，不一定是合法的 UTF-8 |
| `array` | `Array`（在 `types.go`），依 `foreach` 的順序列出每個元素的鍵與值 |
| 聯合型別或沒有宣告型別 | `any`，裡面放上面其中一種 |
| 丟出例外 | 回傳 `*PHPException` 當 `error`，`Class` 是完整類別名稱（開頭不加反斜線），`Message` 是訊息原文；這時另一個回傳值不比對 |
| 正常回傳 | `error` 是 `nil` |

`Array` 的例子：PHP 的 `['a' => 1.5, 'b' => ['x', true]]` 寫成

```go
Array{Entries: []Entry{
	{Key: "a", Value: 1.5},
	{Key: "b", Value: Array{Entries: []Entry{
		{Key: int64(0), Value: "x"},
		{Key: int64(1), Value: true},
	}}},
}}
```

各題的函式都回傳 `(結果, error)`，不代表這一題一定會丟例外。
