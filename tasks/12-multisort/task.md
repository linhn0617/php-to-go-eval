# 把 `Yiisoft\Arrays\ArraySorter::multisort` 改寫成 Go

把 `original.php` 裡的 PHP 函式改寫成 Go，寫在 `solution.go`。行為要和這段 PHP 完全一致，包括錯誤情況；原函式看起來奇怪的行為也要照抄。

- 原始碼：`original.php` 是逐字節錄，出處是 <https://github.com/yiisoft/arrays/blob/5856bd14bdf408df21112666c2ff3b3e72a64086/src/ArraySorter.php#L60-L105>。
- `dependency.php` 是它用到的 `ArrayHelper` 的方法，也是逐字節錄，出處是 <https://github.com/yiisoft/arrays/blob/5856bd14bdf408df21112666c2ff3b3e72a64086/src/ArrayHelper.php#L210-L234>、<https://github.com/yiisoft/arrays/blob/5856bd14bdf408df21112666c2ff3b3e72a64086/src/ArrayHelper.php#L782-L796>、<https://github.com/yiisoft/arrays/blob/5856bd14bdf408df21112666c2ff3b3e72a64086/src/ArrayHelper.php#L1278-L1305>、<https://github.com/yiisoft/arrays/blob/5856bd14bdf408df21112666c2ff3b3e72a64086/src/ArrayHelper.php#L1425-L1429>。
- 除了這些方法，只用到 PHP 內建函式與內建類別。授權見 `LICENSE`。
- 節錄之外，原檔還有這幾行與這個函式有關：

```php
declare(strict_types=1);
namespace Yiisoft\Arrays;
use InvalidArgumentException;
use function array_multisort;
final class ArraySorter
```

## 要實作的函式

```go
package phpport

func Multisort(array Array, key any, direction any, sortFlag any) (Array, error)
```

- PHP 的 `$array` 是傳址參數、函式沒有回傳值。Go 版改成回傳排序後的陣列，不要改動傳進來的 `array`。
- `array` 的每一個元素都是陣列，外層的鍵可以是整數或字串。唯一的例外是參數個數不符、會丟例外的情況，這時元素可能不是陣列。
- `key` 對應 `$key`，是字串，或每一項都是字串的 list。不會是 `Closure`。
- `direction` 對應 `$direction`，是整數，或每一項都是整數的 list；整數只會是 `SORT_ASC`（4）或 `SORT_DESC`（3）。
- `sortFlag` 對應 `$sortFlag`，是整數，或每一項都是整數的 list；整數只會是 `SORT_REGULAR`（0）、`SORT_NUMERIC`（1）、`SORT_STRING`（2）、`SORT_NATURAL`（6）、`SORT_STRING | SORT_FLAG_CASE`（10）或 `SORT_NATURAL | SORT_FLAG_CASE`（14）。
- 四個參數每次都會給，不用處理預設值。
- 拿來排序的值只會是 `nil`、`bool`、`int64`、`float64` 或 `string`，不會是 NaN 或無限大。同一欄裡的值兩兩比較的結果不會互相矛盾，所以排序結果只有一種。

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
