package phpport

// 錯誤實作：值裡剩下的分隔符號，前後的空白被去掉。

import "strings"

// part 是正則的一次比對：separator 是分隔符號的位元組，noSeparator 代表這是一段值。
type part struct {
	text      string
	separator int
}

// 任何位元組（包括 NUL）都可能是分隔符號，所以用位元組以外的值代表沒有。
const noSeparator = -1

func isSpace(c byte) bool { return c == ' ' || (c >= '\t' && c <= '\r') }

func Split(header string, separators string) (Array, error) {
	if separators == "" {
		return Array{}, &PHPException{
			Class: "InvalidArgumentException", Message: "At least one separator must be specified."}
	}
	// PHP 的 trim 會去掉 NUL，但不去掉換頁符號。
	return groupParts(scan(strings.Trim(header, " \n\r\t\v\x00"), separators), separators, true), nil
}

// scan 手寫原本的正則：先試一段值，再試前後可帶空白的分隔符號，都不行就跳過一個位元組。
func scan(s, separators string) []part {
	isSeparator := func(i int) bool { return strings.IndexByte(separators, s[i]) >= 0 }
	var parts []part
	for i := 0; i < len(s); {
		if end := value(s, i, isSeparator); end > i {
			parts = append(parts, part{text: s[i:end], separator: noSeparator})
			i = end
			continue
		}
		end := i
		for end < len(s) && isSpace(s[end]) {
			end++
		}
		// \s* 先吃到底再往回退，所以分隔符號本身是空白時取最後一個。
		k := min(end, len(s)-1)
		for k >= i && !isSeparator(k) {
			k--
		}
		if k < i {
			i++
			continue
		}
		next := k + 1
		for next < len(s) && isSpace(s[next]) {
			next++
		}
		parts = append(parts, part{text: s[i:next], separator: int(s[k])})
		i = next
	}
	return parts
}

// value 回傳從 i 開始的一段值的結尾，沒有就回傳 i。
func value(s string, i int, isSeparator func(int) bool) int {
	if isSpace(s[i]) {
		return i
	}
	for i < len(s) {
		switch {
		case s[i] == '"':
			i = quoted(s, i+1)
		case isSeparator(i):
			return i
		case isSpace(s[i]):
			end := i
			for end < len(s) && isSpace(s[end]) && !isSeparator(end) {
				end++
			}
			if end == len(s) || isSeparator(end) {
				return i
			}
			i = end
		default:
			i++
		}
	}
	return i
}

// quoted 從開頭引號的下一個位元組開始，回傳引號字串的結尾；沒有關閉的引號一路到結尾。
func quoted(s string, i int) int {
	for i < len(s) {
		switch {
		case s[i] == '"':
			return i + 1
		case s[i] == '\\' && (i+1 == len(s) || s[i+1] == '\n'): // 正則的 . 不含換行，引號字串到這裡為止
			return i + 1
		case s[i] == '\\':
			i += 2
		default:
			i++
		}
	}
	return i
}

func groupParts(matches []part, separators string, first bool) Array {
	// PHP 對空字串取 [0] 只有 warning，得到空字串，不會等於任何分隔符號。
	separator := noSeparator
	if separators != "" {
		separator, separators = int(separators[0]), separators[1:]
		if separators == "0" { // substr(...) ?: '' 會把 "0" 也當成空的
			separators = ""
		}
	}
	if separators == "" && !first {
		pieces := []string{""}
		for _, m := range matches {
			if len(pieces) == 1 && m.separator != noSeparator {
				pieces = append(pieces, "")
			} else {
				pieces[len(pieces)-1] += unquote(strings.TrimSpace(m.text))
			}
		}
		return list(pieces)
	}

	var groups [][]part
	open := false
	for _, m := range matches {
		if m.separator != noSeparator && m.separator == separator {
			open = false
			continue
		}
		if !open {
			groups = append(groups, nil)
			open = true
		}
		groups[len(groups)-1] = append(groups[len(groups)-1], m)
	}

	var values []any
	for _, group := range groups {
		if text := unquote(group[0].text); separators == "" && text != "" {
			values = append(values, text)
		} else if nested := groupParts(group, separators, false); len(nested.Entries) > 0 {
			values = append(values, nested)
		}
	}
	return list(values)
}

// unquote 去掉引號，並把反斜線加一個位元組換成那個位元組；不管反斜線在不在引號裡。
func unquote(s string) string {
	var out strings.Builder
	for i := 0; i < len(s); i++ {
		if s[i] == '\\' && i+1 < len(s) && s[i+1] != '\n' {
			i++
		} else if s[i] == '"' {
			continue
		}
		out.WriteByte(s[i])
	}
	return out.String()
}

func list[T any](items []T) Array {
	var out Array
	for i, item := range items {
		out.Entries = append(out.Entries, Entry{Key: int64(i), Value: item})
	}
	return out
}
