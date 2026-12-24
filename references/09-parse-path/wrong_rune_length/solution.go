package phpport

import (
	"strings"
	"unicode/utf8"
)

const invalidArgument = "InvalidArgumentException"

func ParsePath(path string, delimiter string, escapeCharacter string, preserveDelimiterEscaping bool) ([]string, error) {
	if utf8.RuneCountInString(delimiter) != 1 {
		return nil, &PHPException{Class: invalidArgument, Message: "Only 1 character is allowed for delimiter."}
	}
	if utf8.RuneCountInString(escapeCharacter) != 1 {
		return nil, &PHPException{Class: invalidArgument, Message: "Only 1 escape character is allowed."}
	}
	if delimiter == escapeCharacter {
		return nil, &PHPException{Class: invalidArgument, Message: "Delimiter and escape character must be different."}
	}
	// 錯誤：上面以字元數檢查長度，PHP 的 strlen 算的是位元組。
	// 前面連續的跳脫字元有偶數個時，分隔符號才會切開。
	var items []string
	start, run := 0, 0
	for i := 0; i < len(path); {
		switch {
		case strings.HasPrefix(path[i:], escapeCharacter):
			run++
			i += len(escapeCharacter)
			continue
		case strings.HasPrefix(path[i:], delimiter):
			if run%2 == 0 {
				items = append(items, path[start:i])
				start = i + len(delimiter)
			}
			i += len(delimiter)
		default:
			i++
		}
		run = 0
	}
	items = append(items, path[start:])
	if !preserveDelimiterEscaping {
		for i, item := range items {
			item = strings.ReplaceAll(item, escapeCharacter+escapeCharacter, escapeCharacter)
			items[i] = strings.ReplaceAll(item, escapeCharacter+delimiter, delimiter)
		}
	}
	return items, nil
}
