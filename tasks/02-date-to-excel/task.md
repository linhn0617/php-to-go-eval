# 把 `PhpOffice\PhpSpreadsheet\Shared\Date::formattedPHPToExcel` 改寫成 Go

把 `original.php` 裡的 PHP 函式改寫成 Go，寫在 `solution.go`。行為要和這段 PHP 完全一致，包括錯誤情況；原函式看起來奇怪的行為也要照抄。

- 原始碼：`original.php` 是逐字節錄，包含函式用到的兩個類別常數、靜態屬性 `$excelCalendar` 和要改寫的方法，出處是同一個檔案的三段：<https://github.com/PHPOffice/PhpSpreadsheet/blob/def352a2654012f85e79c0a77fef1a76d5988a16/src/PhpSpreadsheet/Shared/Date.php#L19-L20>、<https://github.com/PHPOffice/PhpSpreadsheet/blob/def352a2654012f85e79c0a77fef1a76d5988a16/src/PhpSpreadsheet/Shared/Date.php#L57-L57>、<https://github.com/PHPOffice/PhpSpreadsheet/blob/def352a2654012f85e79c0a77fef1a76d5988a16/src/PhpSpreadsheet/Shared/Date.php#L333-L367>。授權見 `LICENSE`。
- 除此之外只用到 PHP 內建函式。
- 節錄之外，原檔還有這幾行與這個函式有關：

```php
namespace PhpOffice\PhpSpreadsheet\Shared;
class Date
```

## 要實作的函式

```go
package phpport

func FormattedPHPToExcel(year, month, day, hours, minutes int64, seconds, calendar any) (float64, error)
```

- `year`、`month`、`day`、`hours`、`minutes` 對應同名參數，不保證是合法的日期或時間，可以是零、負數或超出平常的範圍；絕對值都不超過 1,000,000,000。
- `seconds` 對應 `$seconds`，只會是 `int64` 或 `float64`，不會是 NaN 或無限大，絕對值不超過 1,000,000,000。
- `calendar` 對應 `$calendar`，只會是 `nil`（PHP 的 `null`）或 `int64`；整數時絕對值不超過 1,000,000,000，不保證是類別常數之一。
- 靜態屬性 `$excelCalendar` 在本題一直是宣告時的初始值 `CALENDAR_WINDOWS_1900`，也就是預設曆法是 Windows 曆法；沒有任何地方呼叫 `setExcelCalendar` 改它。
- 呼叫時七個參數一定都會給值。

## 規則

- 只改 `solution.go`。評分時只取這一個檔案，其他檔案都會換回原檔。可以在裡面新增自己的型別、函式與 import，但套件名、函式名與簽名不能變。
- 只能用 Go 標準庫（Go 1.27）。
- `public_cases.json` 是公開案例，`public_expected.json` 是原 PHP 實際執行的輸出。在這個目錄執行 `go test ./...` 就會逐筆比對。
- 評分另外有一組看不到的案例。全部案例都一致才算通過。
- 比對的基準是 PHP 8.4.29（64 位元）實際執行的結果。只比對回傳值與例外，不比對 PHP 的 warning 或 notice。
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

每一題的函式都回傳 `(結果, error)`，不代表這一題一定會丟例外。
