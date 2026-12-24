package phpport

import (
	"net/url"
)

const (
	PHPQueryRFC1738 int64 = 1
	PHPQueryRFC3986 int64 = 2
)

// 錯誤：直接用 url.ParseQuery。沒有順序、null 與空字串不分、鍵一律是字串、
// 忽略不合法的片段，也不看 urlEncoding。
func Parse(str string, urlEncoding any) (Array, error) {
	values, _ := url.ParseQuery(str)
	var result Array
	for key, items := range values {
		if len(items) == 1 {
			result.Entries = append(result.Entries, Entry{Key: key, Value: items[0]})
			continue
		}
		var list Array
		for i, item := range items {
			list.Entries = append(list.Entries, Entry{Key: int64(i), Value: item})
		}
		result.Entries = append(result.Entries, Entry{Key: key, Value: list})
	}
	return result, nil
}
