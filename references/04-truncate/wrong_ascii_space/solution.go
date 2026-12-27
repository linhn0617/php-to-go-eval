package phpport

import (
	"unicode/utf8"
)

// Truncate 對應 Nette\Utils\Strings::truncate。
// 錯在：把 \s 當成 ASCII 空白（Go regexp 的 \s），PHP 的 u 修飾詞下它涵蓋 Unicode 空白。
func Truncate(s string, maxLen int64, appendStr string) (string, error) {
	runes := []rune(s)
	if int64(len(runes)) <= maxLen {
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
	return r <= '/' || (r >= ':' && r <= '@') || (r >= '[' && r <= '`') || (r >= '{' && r <= '~')
}
