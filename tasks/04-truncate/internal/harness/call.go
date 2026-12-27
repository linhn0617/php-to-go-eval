package harness

import "phpport"

func call(args []any) (any, error) {
	return phpport.Truncate(args[0].(string), args[1].(int64), args[2].(string))
}
