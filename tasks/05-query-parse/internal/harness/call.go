package harness

import "phpport"

func call(args []any) (any, error) {
	return phpport.Parse(args[0].(string), args[1])
}
