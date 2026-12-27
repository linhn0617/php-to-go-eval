package phpport

import (
	"unicode"
	"unicode/utf8"
)

// Truncate 對應 Nette\Utils\Strings::truncate。
// 錯在：自作主張讓空字串直接回傳，原函式在上限是負數時仍回傳結尾字串。
func Truncate(s string, maxLen int64, appendStr string) (string, error) {
	runes := []rune(s)
	if s == "" || int64(len(runes)) <= maxLen {
		return s, nil
	}
	n := maxLen - int64(utf8.RuneCountInString(appendStr))
	if n < 1 {
		return appendStr, nil
	}
	// lookahead 不佔長度：找最大的 k（不超過 n），使索引 k 的字元是分詞字元。
	for k := n; k >= 1; k-- {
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
