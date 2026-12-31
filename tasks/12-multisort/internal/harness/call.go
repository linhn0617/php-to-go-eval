package harness

import "phpport"

func call(args []any) (any, error) {
	return phpport.Multisort(args[0].(phpport.Array), args[1], args[2], args[3])
}
