# 把 `Cron\CronExpression::getMultipleRunDates` 改寫成 Go

把 `original.php` 裡的 PHP 函式改寫成 Go，寫在 `solution.go`。行為要和這段 PHP 完全一致，包括錯誤情況；原函式看起來奇怪的行為也要照抄。

- 原始碼：`original.php` 是逐字節錄，包含要改寫的 `getMultipleRunDates`、建構子，和同一個類別裡它們會用到的方法，出處是 <https://github.com/dragonmantank/cron-expression/blob/4189372ffeff09bf14f731f67a9de90c7b413ebe/src/Cron/CronExpression.php#L30-L79>、<https://github.com/dragonmantank/cron-expression/blob/4189372ffeff09bf14f731f67a9de90c7b413ebe/src/Cron/CronExpression.php#L174-L253>、<https://github.com/dragonmantank/cron-expression/blob/4189372ffeff09bf14f731f67a9de90c7b413ebe/src/Cron/CronExpression.php#L315-L383>、<https://github.com/dragonmantank/cron-expression/blob/4189372ffeff09bf14f731f67a9de90c7b413ebe/src/Cron/CronExpression.php#L446-L590>。
- `dependency.php` 是它用到的介面與類別，也是逐字節錄，依序是 `FieldInterface`、`AbstractField`、`MinutesField`、`HoursField`、`DayOfMonthField`、`MonthField`、`DayOfWeekField`、`FieldFactoryInterface`、`FieldFactory`，每個檔案開頭都有 `declare(strict_types=1);`，出處是 <https://github.com/dragonmantank/cron-expression/blob/4189372ffeff09bf14f731f67a9de90c7b413ebe/src/Cron/FieldInterface.php#L5-L46>、<https://github.com/dragonmantank/cron-expression/blob/4189372ffeff09bf14f731f67a9de90c7b413ebe/src/Cron/AbstractField.php#L5-L345>、<https://github.com/dragonmantank/cron-expression/blob/4189372ffeff09bf14f731f67a9de90c7b413ebe/src/Cron/MinutesField.php#L5-L104>、<https://github.com/dragonmantank/cron-expression/blob/4189372ffeff09bf14f731f67a9de90c7b413ebe/src/Cron/HoursField.php#L5-L227>、<https://github.com/dragonmantank/cron-expression/blob/4189372ffeff09bf14f731f67a9de90c7b413ebe/src/Cron/DayOfMonthField.php#L5-L164>、<https://github.com/dragonmantank/cron-expression/blob/4189372ffeff09bf14f731f67a9de90c7b413ebe/src/Cron/MonthField.php#L5-L61>、<https://github.com/dragonmantank/cron-expression/blob/4189372ffeff09bf14f731f67a9de90c7b413ebe/src/Cron/DayOfWeekField.php#L5-L194>、<https://github.com/dragonmantank/cron-expression/blob/4189372ffeff09bf14f731f67a9de90c7b413ebe/src/Cron/FieldFactoryInterface.php#L3-L8>、<https://github.com/dragonmantank/cron-expression/blob/4189372ffeff09bf14f731f67a9de90c7b413ebe/src/Cron/FieldFactory.php#L5-L52>。
- 授權見 `LICENSE`。
- 節錄之外，原檔還有這幾行與這個函式有關：

```php
declare(strict_types=1);
namespace Cron;
use DateTime;
use DateTimeImmutable;
use DateTimeInterface;
use DateTimeZone;
use Exception;
use InvalidArgumentException;
use RuntimeException;
class CronExpression
```

標準答案是執行下面這個函式得到的，它只負責把字串換成物件、把結果換成字串：

```php
function runDates(string $expression, string $currentTime, string $timeZone, int $total, bool $invert, bool $allowCurrentDate): array
{
    $current = (new DateTime($currentTime))->setTimezone(new DateTimeZone($timeZone));
    $dates = (new Cron\CronExpression($expression))->getMultipleRunDates($total, $current, $invert, $allowCurrentDate);

    return array_map(static fn (DateTime $date): string => $date->format('Y-m-d H:i:sP'), $dates);
}
```

## 要實作的函式

```go
package phpport

func RunDates(expression, currentTime, timeZone string, total int64, invert, allowCurrentDate bool) (Array, error)
```

- 六個參數依序對應上面 `runDates` 的參數；回傳的 `Array` 是字串的 list，找不到任何時間時是空的。
- `currentTime` 的格式固定是 `2020-01-31 09:05:00+00:00`，年份在 2000 到 2036；時差就是 `timeZone` 在那一刻的時差。
- `timeZone` 是 IANA 時區名稱。`internal/harness/call.go` 已經匯入 `time/tzdata`，所以 `time.LoadLocation` 在任何環境都能用。案例只用 PHP 與 Go 內建時區資料相同的地區與年份。
- `total` 在 1 到 9。
- `expression` 是 ASCII。步長（`/` 後面）是不帶正負號的數字；分鐘欄與小時欄的範圍，起點不大於終點；分鐘欄用逗號列出好幾項時，各項用 PHP 的 `sort` 排序，彼此的先後不會互相矛盾。
- 日與星期兩欄都有限制時，兩邊各自都找得到至少一個時間。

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
