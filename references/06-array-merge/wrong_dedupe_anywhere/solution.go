package phpport

// Merge 對應 Yiisoft\Arrays\ArrayHelper::merge。
// 錯在：同鍵不同值時，先看整個結果有沒有這個值，有就不附加（像 array_unique）。
func Merge(arrays ...Array) (Array, error) {
	return doMerge(arrays), nil
}

// phpArray 是保留插入順序的陣列；next 是 $result[] 會拿到的整數鍵（最大整數鍵加一，可以是負數）。
type phpArray struct {
	entries []Entry
	at      map[any]int
	next    int64
	hasInt  bool
}

func (p *phpArray) set(key, value any) {
	if i, ok := p.at[key]; ok {
		p.entries[i].Value = value
		return
	}
	p.at[key] = len(p.entries)
	p.entries = append(p.entries, Entry{Key: key, Value: value})
	if n, ok := key.(int64); ok && (!p.hasInt || n >= p.next) {
		p.next, p.hasInt = n+1, true
	}
}

func doMerge(arrays []Array) Array {
	result := &phpArray{at: map[any]int{}}
	for n, array := range arrays {
		for _, entry := range array.Entries {
			if n == 0 {
				result.set(entry.Key, entry.Value)
				continue
			}
			i, exists := result.at[entry.Key]
			if _, integer := entry.Key.(int64); integer {
				if !exists {
					result.set(entry.Key, entry.Value)
				} else if !identical(result.entries[i].Value, entry.Value) {
					present := false
					for _, other := range result.entries {
						present = present || identical(other.Value, entry.Value)
					}
					if !present {
						result.set(result.next, entry.Value)
					}
				}
				continue
			}
			if exists {
				old, oldIsArray := result.entries[i].Value.(Array)
				added, addedIsArray := entry.Value.(Array)
				if oldIsArray && addedIsArray {
					result.set(entry.Key, doMerge([]Array{old, added}))
					continue
				}
			}
			result.set(entry.Key, entry.Value)
		}
	}
	return Array{Entries: result.entries}
}

// identical 是 PHP 的 ===：型別相同；陣列還要鍵、值、順序都相同。
func identical(a, b any) bool {
	left, ok := a.(Array)
	if !ok {
		// 介面值的 == 會先比動態型別，浮點數的 0 和 -0 相等，和 PHP 一樣。
		if _, other := b.(Array); other {
			return false
		}
		return a == b
	}
	right, ok := b.(Array)
	if !ok || len(left.Entries) != len(right.Entries) {
		return false
	}
	for i, entry := range left.Entries {
		if entry.Key != right.Entries[i].Key || !identical(entry.Value, right.Entries[i].Value) {
			return false
		}
	}
	return true
}
