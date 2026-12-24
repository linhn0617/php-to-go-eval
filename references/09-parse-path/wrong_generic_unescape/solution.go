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
	// 錯誤：把跳脫當成一般的「跳過下一個字元」，跳脫字元後面不論接什麼都把它拿掉。
	var items []string
	var item strings.Builder
	for i := 0; i < len(path); i++ {
		switch path[i] {
		case escapeCharacter[0]:
			if preserveDelimiterEscaping {
				item.WriteByte(path[i])
			}
			if i+1 < len(path) {
				i++
				item.WriteByte(path[i])
			}
		case delimiter[0]:
			items = append(items, item.String())
			item.Reset()
		default:
			item.WriteByte(path[i])
		}
	}
	return append(items, item.String()), nil
}
