package phpport

import (
	"net/url"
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

// 錯誤：標準庫遇到不合法的 %XX 會整串回報錯誤，這裡退回整串原文，
// 同一字串裡合法的 %XX 與加號也就沒有解碼。
func decode(s string, mode any) string {
	var out string
	var err error
	switch mode {
	case true, PHPQueryRFC1738:
		out, err = url.QueryUnescape(s)
	case PHPQueryRFC3986:
		out, err = url.PathUnescape(s)
	default:
		return s
	}
	if err != nil {
		return s
	}
	return out
}
