package harness

import "phpport"

func call(args []any) (any, error) {
	arrays := make([]phpport.Array, len(args))
	for i, a := range args {
		arrays[i] = a.(phpport.Array)
	}
	return phpport.Merge(arrays...)
}
