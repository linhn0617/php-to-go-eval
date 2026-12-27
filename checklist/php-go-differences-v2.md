# PHP 8.x 改寫 Go：行為差異清單

每條依序是 PHP 行為、Go 直覺寫法的落差、「查」的方法。大致按常見程度與影響排序。

1. **鬆散比較**：`==`、`in_array`（未開 strict）會轉型，`"10" == "1e1"` 為真；8.0 起 `0 == "a"` 為假。Go 只做字串逐位元組比較。查：逐一確認兩端型別，需要數值比較就明寫解析。
2. **真假值**：`""`、`"0"`、`0`、`0.0`、`[]`、`null` 都是假，`empty()` 同理。`s != ""` 會放過 `"0"`。查：每個 `if ($x)`、`!`、`empty` 列出可能的值。
3. **請求間狀態**：PHP 每個請求重新開始，全域變數、`static` 變數與屬性回到初始值（持久連線等例外）。Go 套件層級變數跨請求常駐，且多個 goroutine 並行讀寫，會累積、串資料、競爭。查：改為請求範圍；必須共享者加鎖，跑 `-race`。
4. **不存在、null、零值**：`isset` 對 null 值回 false，`array_key_exists` 回 true。Go map 缺鍵得零值。查：map 用 `v, ok :=`。指標欄位分不出 JSON 缺鍵與 null，需解到 `map[string]json.RawMessage`：先看鍵在不在，再看值是否為 `null`。
5. **找不到的值**：`strpos` 找不到回 `false`，開頭命中回 `0`；`strings.Index` 找不到回 `-1`。把 `!== false` 寫成 `> 0` 會漏掉開頭。查：一律用 `>= 0` 或 `strings.Contains`。
6. **物件共用**：PHP 物件指派、傳參後指向同一實例，改屬性外面看得到；`clone` 是淺複製。Go struct 指派、傳參是副本，修改遺失（內部 slice、map、指標仍共享）。查：需要共用處傳 `*T`。
7. **陣列指派是複製**：Go 的 slice、map 指派或傳參後仍共享資料；`range` 的值變數則是副本，改它無效。查：需要獨立副本用 `slices.Clone`、`maps.Clone`（淺複製）；要改元素用索引。
8. **陣列有順序**：PHP 陣列是有序 map；Go map 走訪順序不保證。查：凡走訪會影響輸出者，另存鍵的 slice。
9. **JSON 陣列或物件**：鍵非從 0 起連續時，`json_encode` 輸出物件；空陣列預設為 `[]`。Go 的 nil slice、nil map 都輸出 `null`；非 nil map 才是物件，且鍵排序；未匯出欄位消失。查：逐欄比對空值、缺口、順序。
10. **JSON 解碼**：解到 `any` 時 Go 數字一律 `float64`，大整數失真；PHP 的整數超出 int 範圍才變 float，帶小數點或指數的一律 float。Go 把 `1.0`、`1e2` 解進 int 欄位會回錯誤；struct 欄位名不分大小寫。查：用明確型別或 `Decoder.UseNumber`。
11. **字串轉數字**：`(int)"12abc"` 得 12。PHP 會跳過數字前面的空白（空格、`\t`、`\n`、`\r`、`\v`、`\f`）：`(int)" 42"` 得 42，`(float)" 1.5"` 得 1.5，`is_numeric(" 42")` 為真（8.0 起結尾空白也算）。`strconv.Atoi`、`ParseFloat` 對 `12abc` 及前後空白都回錯誤。超出範圍時 Atoi 回極值加錯誤。查：列出髒輸入，決定容錯規則，不可丟掉 err。
12. **純量轉字串**：PHP 的 `true` 為 `"1"`，`false`、`null` 為 `""`；`fmt.Sprint` 得 `true`、`false`、`<nil>`。兩個浮點變數 0.1 與 0.2 相加：PHP（預設 `precision=14`）得 `0.3`，Go 得 `0.30000000000000004`（Go 直接寫常數 `0.1+0.2` 會得 `0.3`）；`1000000.0` 分別是 `1000000`、`1e+06`；大數指數寫法如 `1.0E+15` 對 `1e+15`。`json_encode` 又是另一套。查：逐型別明寫格式化。
13. **失敗的形式**：PHP 讀缺鍵給警告並得 null，流程繼續；`preg_match` 失敗回 false、不匹配回 0。Go slice 越界是 panic，失敗多以 `error` 回傳。查：每個錯誤分支寫明對應行為。
14. **除法與取餘**：PHP `7/2` 得 3.5，Go 整數得 3。PHP `%` 先把運算元轉 int，Go 的 `%` 不收浮點數。除以零：PHP 的 `/`、`%` 都丟 `DivisionByZeroError`（含浮點）；Go 整數 panic，浮點得 ±Inf，`0/0` 得 NaN。查：逐一看型別與除數。
15. **捨入**：`round`、`number_format` 逢五進位（`round` 遠離零，可帶位數）。Go `math.Round` 只到整數；`Sprintf("%.0f", 2.5)` 得 `"2"`。查：金額與顯示值測 .5、負數、大數。
16. **字串是位元組**：兩邊 `strlen`／`len` 都算位元組，但 `substr` 超界回空字串、接受負值，Go 切片會 panic。`range` 字串走 rune。查：補邊界檢查；切多位元組字元用 `[]rune`。
17. **時區**：輸入字串未帶時區、且未另傳 `DateTimeZone` 時，PHP 才用預設時區（未設定為 UTC）解析。`date()` 用預設時區格式化，DateTime 物件用自己的時區。Go `time.Parse` 無時區資訊給 UTC，`time.Unix`、`time.Now` 用系統本地時區。查：明指 `Location`（`ParseInLocation`、`t.In`）。格式字串語法也不同。
18. **整數溢位**：PHP 加、減、乘、`++` 溢位轉 float，位移不會（照樣丟位元）；Go 整數運算一律默默繞回。查：累加、乘法、雜湊算式檢查上界，必要時用 `math/bits` 或 `math/big`。
19. **大小寫與去空白**：8.2 起 `strtolower` 只轉 ASCII，`strings.ToLower` 轉全部 Unicode。`trim` 去 NUL、不去 Unicode 空白（`\f` 8.6 起才去）；`TrimSpace` 相反。查：用 `strings.Trim` 指定相同字元集。
20. **排序穩定性**：8.0 起 `sort` 系列穩定；`sort.Slice`、`slices.SortFunc` 不保證。查：改用 `slices.SortStableFunc`；預設旗標下數字字串按數值比，比較函式要照做。
21. **鍵會轉型**：鍵 `"8"`、`8.7`、`true`、`null` 分別變 `8`、`8`、`1`、`""`（`"08"` 不變）；小數鍵自 8.1 起、null 鍵自 8.5 起發 Deprecated。Go 不轉，原本互相覆蓋的鍵會並存。查：建鍵前先正規化。
22. **JSON 跳脫**：PHP 預設跳脫 `/` 與非 ASCII 字元；Go 不跳脫這兩者（U+2028、U+2029 例外，照樣跳脫），卻跳脫 `< > &`。遇無效 UTF-8，PHP 預設失敗，Go（`encoding/json`）默默換成 U+FFFD。查：需逐位元組相同（簽章、快取鍵）時做樣本比對。
23. **HTML 跳脫**：8.1 起 `htmlspecialchars` 預設含單引號，輸出 `&quot;`、`&#039;`；`html.EscapeString` 輸出 `&#34;`、`&#39;`。無效 UTF-8：PHP 預設旗標換成 U+FFFD，自訂旗標沒帶 `ENT_SUBSTITUTE`（或 `ENT_IGNORE`）時整串變空字串；Go 原樣保留。Go 也沒有 `double_encode=false`。查：比對輸出，先驗 UTF-8。
24. **正規表示式**：Go 用 RE2，沒有前後環顧與反向參照。PCRE 的 `$` 預設也匹配結尾換行之前，Go 不會。查：逐條編譯並用含換行、非 ASCII 的輸入比對。
25. **URL 編碼**：`urlencode` 空白成 `+`、`~` 成 `%7E`；`url.QueryEscape` 保留 `~`。`rawurlencode` 與 `url.PathEscape` 也非完全對應。查：用特殊字元樣本比對。
