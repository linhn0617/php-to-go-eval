# 把 `Nette\Utils\Strings::truncate` 改寫成 Go

把 `original.php` 裡的 PHP 函式改寫成 Go，寫在 `solution.go`。行為要和這段 PHP 完全一致，包括錯誤情況；原函式看起來奇怪的行為也要照抄。

- 原始碼：`original.php` 是逐字節錄，包含要改寫的 `truncate` 和它呼叫到的同類別方法，依序是五段：
  - `substring`：<https://github.com/nette/utils/blob/a3f9e75b5f669d6fa509343d14b450a66212c7a6/src/Utils/Strings.php#L110-L128>
  - `truncate`：<https://github.com/nette/utils/blob/a3f9e75b5f669d6fa509343d14b450a66212c7a6/src/Utils/Strings.php#L256-L276>
  - `length`：<https://github.com/nette/utils/blob/a3f9e75b5f669d6fa509343d14b450a66212c7a6/src/Utils/Strings.php#L389-L400>
  - `match`：<https://github.com/nette/utils/blob/a3f9e75b5f669d6fa509343d14b450a66212c7a6/src/Utils/Strings.php#L552-L586>
  - `pcre`：<https://github.com/nette/utils/blob/a3f9e75b5f669d6fa509343d14b450a66212c7a6/src/Utils/Strings.php#L721-L741>
- `dependency.php` 是 `pcre` 呼叫的另一個類別 `Callback`（`final class`，同一個命名空間）的 `invokeSafe`，也是逐字節錄，出處是 <https://github.com/nette/utils/blob/a3f9e75b5f669d6fa509343d14b450a66212c7a6/src/Utils/Callback.php#L21-L50>。它只是在呼叫內建函式時暫時換掉錯誤處理器。
- 節錄裡提到的其他類別（例外類別等）在這一題的輸入範圍內不會用到，所以沒有附上。授權見 `LICENSE`。
- PHP 執行時有載入 `mbstring` 擴充。
- 節錄之外，原檔還有這幾行與這個函式有關：

```php
<?php declare(strict_types=1);
namespace Nette\Utils;
class Strings
```

## 要實作的函式

```go
package phpport

func Truncate(s string, maxLen int64, appendStr string) (string, error)
```

- 三個參數依序對應 `$s`、`$maxLen`、`$append`。呼叫時一定會給值，不需要處理預設值。
- `s` 與 `appendStr` 一定是合法的 UTF-8，內容可以是任何字元。`s` 最多 20000 個位元組。
- `maxLen` 不小於 -1000000，上限是 `int64` 的最大值。
- 在這個範圍內原函式不會丟例外。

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
