package phpport

import "strings"

const invalidArgument = "InvalidArgumentException"

func ParsePath(path string, delimiter string, escapeCharacter string, preserveDelimiterEscaping bool) ([]string, error) {
	if len(delimiter) != 1 {
		return nil, &PHPException{Class: invalidArgument, Message: "Only 1 character is allowed for delimiter."}
	}
	if len(escapeCharacter) != 1 {
		return nil, &PHPException{Class: invalidArgument, Message: "Only 1 escape character is allowed."}
	}
	if delimiter == escapeCharacter {
		return nil, &PHPException{Class: invalidArgument, Message: "Delimiter and escape character must be different."}
	}
	// 錯誤：只看前一個字元是不是跳脫字元，沒有數連續幾個。
	var items []string
	start := 0
	for i := range len(path) {
		if path[i] == delimiter[0] && (i == 0 || path[i-1] != escapeCharacter[0]) {
			items = append(items, path[start:i])
			start = i + 1
		}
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
