package harness

import "phpport"

func call(args []any) (any, error) {
	return phpport.FormatTime(args[0], args[1].(int64))
}
