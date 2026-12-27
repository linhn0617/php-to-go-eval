# 把 CodeIgniter 4 `Rules` 的五個驗證規則改寫成 Go

把 `original.php` 裡的五個 PHP 方法改寫成 Go，寫在 `solution.go`。行為要和這段 PHP 完全一致；原函式看起來奇怪的行為也要照抄。

- 原始碼：`original.php` 是逐字節錄，依序是三段：
  - `greater_than`、`greater_than_equal_to`：<https://github.com/codeigniter4/CodeIgniter4/blob/701cf7ba10b06639d323678ab1fb71d1c8e9b914/system/Validation/Rules.php#L83-L104>
  - `in_list`：<https://github.com/codeigniter4/CodeIgniter4/blob/701cf7ba10b06639d323678ab1fb71d1c8e9b914/system/Validation/Rules.php#L140-L149>
  - `less_than`、`less_than_equal_to`：<https://github.com/codeigniter4/CodeIgniter4/blob/701cf7ba10b06639d323678ab1fb71d1c8e9b914/system/Validation/Rules.php#L225-L246>
- 這五個方法只用到 PHP 內建函式，不用到類別的狀態。授權見 `LICENSE`。
- 節錄之外，原檔還有這幾行與這些方法有關：

```php
declare(strict_types=1);
namespace CodeIgniter\Validation;
class Rules
```

## 要實作的函式

```go
package phpport

func GreaterThan(str any, min string) (bool, error)        // greater_than
func GreaterThanEqualTo(str any, min string) (bool, error) // greater_than_equal_to
func LessThan(str any, max string) (bool, error)           // less_than
func LessThanEqualTo(str any, max string) (bool, error)    // less_than_equal_to
func InList(value any, list string) (bool, error)          // in_list
```

- `str`、`value` 對應同名的 PHP 參數，裡面是 `nil`、`bool`、`int64`、`float64`（有限值）或 `string`；不會是陣列或物件。
- `min`、`max`、`list` 對應同名的 PHP 參數，可以是任何字串。
- 不論參數或值，字串裡以整數寫法（沒有小數點與指數）表示的數字不超出 `int64`，其他寫法的數字不超出 `float64` 的有限範圍，不需要處理超出的情況。
- 這五個函式都不會丟例外，`error` 一律回傳 `nil`。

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
