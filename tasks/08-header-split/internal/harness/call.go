package harness

import "phpport"

func call(args []any) (any, error) {
	return phpport.Split(args[0].(string), args[1].(string))
}
