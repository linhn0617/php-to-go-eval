    /**
     * Merges two or more arrays into one recursively. If each array has an element with the same string key value,
     * the latter will overwrite the former (different from {@see array_merge_recursive()}). Recursive merging will be
     * conducted if both arrays have an element of array type and are having the same key. For integer-keyed elements,
     * the elements from the latter array will be appended to the former array.
     *
     * @param array<array-key, mixed> ...$arrays Arrays to be merged.
     *
     * @return array<array-key, mixed> The merged array (the original arrays are not changed).
     */
    public static function merge(...$arrays): array
    {
        return self::doMerge($arrays, null);
    }

    /**
     * @param array<array-key, mixed>[] $arrays
     *
     * @return array<array-key, mixed>
     */
    private static function doMerge(array $arrays, ?int $depth, int $currentDepth = 0): array
    {
        $result = array_shift($arrays) ?: [];
        while (!empty($arrays)) {
            foreach (array_shift($arrays) as $key => $value) {
                if (is_int($key)) {
                    if (array_key_exists($key, $result)) {
                        if ($result[$key] !== $value) {
                            $result[] = $value;
                        }
                    } else {
                        $result[$key] = $value;
                    }
                } elseif (
                    isset($result[$key])
                    && ($depth === null || $currentDepth < $depth)
                    && is_array($value)
                    && is_array($result[$key])
                ) {
                    $result[$key] = self::doMerge([$result[$key], $value], $depth, $currentDepth + 1);
                } else {
                    $result[$key] = $value;
                }
            }
        }
        return $result;
    }
