# 把 `Symfony\Component\Dotenv\Dotenv::parse` 改寫成 Go

把 `original.php` 裡的 PHP 函式改寫成 Go，寫在 `solution.go`。行為要和這段 PHP 完全一致，包括錯誤情況；原函式看起來奇怪的行為也要照抄。

- 原始碼：`original.php` 是逐字節錄，包含要改寫的 `parse` 和同一個類別裡它會用到的常數、屬性與方法，出處是 <https://github.com/symfony/dotenv/blob/c3cfec636761ff829601e0a43c82c10189517829/Dotenv.php#L29-L45>、<https://github.com/symfony/dotenv/blob/c3cfec636761ff829601e0a43c82c10189517829/Dotenv.php#L262-L309>、<https://github.com/symfony/dotenv/blob/c3cfec636761ff829601e0a43c82c10189517829/Dotenv.php#L359-L774>。
- `dependency.php` 是它用到的兩個類別，也是逐字節錄，依序是 `FormatException`、`FormatExceptionContext`，出處是 <https://github.com/symfony/dotenv/blob/c3cfec636761ff829601e0a43c82c10189517829/Exception/FormatException.php#L12-L34>、<https://github.com/symfony/dotenv/blob/c3cfec636761ff829601e0a43c82c10189517829/Exception/FormatExceptionContext.php#L12-L44>。
- 授權見 `LICENSE`。
- 節錄之外，原檔還有這幾行與這個函式有關：

```php
namespace Symfony\Component\Dotenv;
use Symfony\Component\Dotenv\Exception\FormatException;
use Symfony\Component\Dotenv\Exception\FormatExceptionContext;
use Symfony\Component\Process\Exception\ExceptionInterface as ProcessException;
use Symfony\Component\Process\Process;
final class Dotenv
```

標準答案是執行下面這個函式得到的，它先清空所有環境變數再呼叫 `parse`：

```php
function parseEnv(string $data): array
{
    foreach (array_keys(getenv()) as $name) {
        putenv($name);
    }
    $_ENV = $_SERVER = [];

    return (new Symfony\Component\Dotenv\Dotenv())->parse($data);
}
```

## 要實作的函式

```go
package phpport

func Parse(data string) (Array, error)
```

- `data` 對應 `$data`，是合法的 UTF-8，不含 NUL 字元；`$path` 用預設值 `.env`。
- 環境變數一律當成不存在：`$_ENV`、`$_SERVER` 是空的，`getenv` 查什麼都是 `false`。不要去讀 Go 行程的環境變數。
- 輸入不會讓 PHP 真的去執行 `$(...)` 裡的指令，也就是不會走到 `resolveCommands` 裡建立 `Process` 的那一行；括號沒有關上、或 `$` 被跳脫的寫法仍然會出現。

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
