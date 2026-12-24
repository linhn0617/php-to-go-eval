package harness

import "phpport"

func call(args []any) (any, error) {
	return phpport.ParsePath(args[0].(string), args[1].(string), args[2].(string), args[3].(bool))
}
