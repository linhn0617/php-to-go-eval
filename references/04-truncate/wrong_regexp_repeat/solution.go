package phpport

import (
	"fmt"
	"regexp"
	"unicode/utf8"
)

// Truncate 對應 Nette\Utils\Strings::truncate。
// 錯在：直接用 Go regexp 的 {1,n} 改寫，重複次數超過 1000 就編譯不過。
func Truncate(s string, maxLen int64, appendStr string) (string, error) {
	runes := []rune(s)
	if int64(len(runes)) <= maxLen {
		return s, nil
	}
	n := maxLen - int64(utf8.RuneCountInString(appendStr))
	if n < 1 {
		return appendStr, nil
	}
	pattern := fmt.Sprintf("(?s)^(.{1,%d})[\\s\\v\\p{Z}\\x{85}\\x{180E}\\x00-/:-@\\[-`{-~]", n)
	if m := regexp.MustCompile(pattern).FindStringSubmatch(s); m != nil {
		return m[1] + appendStr, nil
	}
	return string(runes[:n]) + appendStr, nil
}
