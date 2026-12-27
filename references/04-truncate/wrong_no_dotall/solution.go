package phpport

import (
	"unicode"
	"unicode/utf8"
)

// Truncate 對應 Nette\Utils\Strings::truncate。
// 錯在：漏掉 s 修飾詞，讓 . 跨不過換行。
func Truncate(s string, maxLen int64, appendStr string) (string, error) {
	runes := []rune(s)
	if int64(len(runes)) <= maxLen {
		return s, nil
	}
	n := maxLen - int64(utf8.RuneCountInString(appendStr))
	if n < 1 {
		return appendStr, nil
	}
	limit := n
	for i := int64(0); i < limit; i++ {
		if runes[i] == '\n' {
			limit = i
		}
	}
	for k := limit; k >= 1; k-- {
		if isBreak(runes[k]) {
			return string(runes[:k]) + appendStr, nil
		}
	}
	return string(runes[:n]) + appendStr, nil
}

// isBreak 對應 lookahead 裡的字元類別。
func isBreak(r rune) bool {
	return r <= '/' || (r >= ':' && r <= '@') || (r >= '[' && r <= '`') || (r >= '{' && r <= '~') ||
		unicode.IsSpace(r) || r == 0x180E
}
