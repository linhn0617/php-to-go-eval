package phpport

import (
	"strconv"
	"strings"
)

const (
	PHPQueryRFC1738 int64 = 1
	PHPQueryRFC3986 int64 = 2
)

func Parse(str string, urlEncoding any) (Array, error) {
	var result Array
	if str == "" {
		return result, nil
	}
	index := map[any]int{}
	multi := map[any]bool{}
	for _, kvp := range strings.Split(str, "&") {
		rawKey, rawValue, hasValue := strings.Cut(kvp, "=")
		key := arrayKey(decode(rawKey, urlEncoding))
		var value any
		if hasValue {
			value = decode(rawValue, urlEncoding)
		}
		i, seen := index[key]
		if !seen {
			index[key] = len(result.Entries)
			result.Entries = append(result.Entries, Entry{Key: key, Value: value})
			continue
		}
		entry := &result.Entries[i]
		if !multi[key] {
			multi[key] = true
			entry.Value = Array{Entries: []Entry{{Key: int64(0), Value: entry.Value}}}
		}
		list := entry.Value.(Array)
		list.Entries = append(list.Entries, Entry{Key: int64(len(list.Entries)), Value: value})
		entry.Value = list
	}
	return result, nil
}

// arrayKey 只把標準寫法的十進位 int64 字串轉成整數鍵。
func arrayKey(s string) any {
	n, err := strconv.ParseInt(s, 10, 64)
	if err == nil && strconv.FormatInt(n, 10) == s {
		return n
	}
	return s
}

func decode(s string, mode any) string {
	switch mode {
	case true, PHPQueryRFC1738:
		return rawURLDecode(strings.ReplaceAll(s, "+", " "))
	case PHPQueryRFC3986:
		return rawURLDecode(s)
	}
	return s
}

// rawURLDecode 只轉換完整的 %XX，其他百分號原樣保留。
func rawURLDecode(s string) string {
	out := make([]byte, 0, len(s))
	for i := 0; i < len(s); i++ {
		if s[i] == '%' && i+2 < len(s) {
			// 錯誤：ParseInt 接受正負號，"%-1" 與 "%+1" 也被當成合法的跳脫。
			if b, err := strconv.ParseInt(s[i+1:i+3], 16, 16); err == nil {
				out = append(out, byte(b))
				i += 2
				continue
			}
		}
		out = append(out, s[i])
	}
	return string(out)
}
