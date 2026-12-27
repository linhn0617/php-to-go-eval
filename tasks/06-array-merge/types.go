package phpport

// 這個檔案定義 PHP 值在 Go 的表示法，各題共用同一份。評分時會換回原檔，請不要修改。

// Array 對應 PHP 的 array（不論是 list 還是關聯陣列）。
// Entries 依 PHP foreach 的走訪順序排列；空陣列就是沒有任何 Entry。
type Array struct {
	Entries []Entry
}

// Entry 是陣列的一個元素。
// Key 是 int64（PHP int 鍵）或 string（PHP string 鍵）。
// Value 是 nil、bool、int64、float64、string 或 Array。
type Entry struct {
	Key   any
	Value any
}

// PHPException 對應 PHP 丟出的例外，以 error 回傳。
type PHPException struct {
	Class   string // 完整類別名稱，開頭不加反斜線，例如 "RuntimeException"
	Message string // 例外訊息原文
}

func (e *PHPException) Error() string { return e.Class + ": " + e.Message }
