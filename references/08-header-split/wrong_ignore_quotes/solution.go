package phpport

import "strings"

// 錯誤實作：逐層用 strings.Split 切開，切的時候不管引號，最後才去掉引號。

func Split(header string, separators string) (Array, error) {
	if separators == "" {
		return Array{}, &PHPException{
			Class: "InvalidArgumentException", Message: "At least one separator must be specified."}
	}
	return split(strings.TrimSpace(header), separators, true), nil
}

func split(s, separators string, first bool) Array {
	var out Array
	add := func(v any) { out.Entries = append(out.Entries, Entry{Key: int64(len(out.Entries)), Value: v}) }
	if len(separators) == 1 && !first {
		for _, piece := range strings.SplitN(s, separators, 2) {
			add(clean(piece))
		}
		return out
	}
	for _, piece := range strings.Split(s, separators[:1]) {
		if piece = strings.TrimSpace(piece); piece == "" {
			continue
		}
		if len(separators) == 1 {
			add(clean(piece))
		} else if nested := split(piece, separators[1:], false); len(nested.Entries) > 0 {
			add(nested)
		}
	}
	return out
}

func clean(s string) string {
	return strings.ReplaceAll(strings.ReplaceAll(strings.TrimSpace(s), `"`, ""), `\`, "")
}
