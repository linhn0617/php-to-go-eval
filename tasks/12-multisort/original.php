    public static function multisort(
        array &$array,
        array|Closure|string $key,
        array|int $direction = SORT_ASC,
        array|int $sortFlag = SORT_REGULAR,
    ): void {
        $count = count($array);
        if ($count === 0) {
            return;
        }

        $keys = is_array($key) ? $key : [$key];
        $keysCount = count($keys);
        if ($keysCount === 0) {
            return;
        }

        if (is_array($direction) && count($direction) !== $keysCount) {
            throw new InvalidArgumentException('The length of $direction parameter must be the same as that of $keys.');
        }
        if (is_array($sortFlag) && count($sortFlag) !== $keysCount) {
            throw new InvalidArgumentException('The length of $sortFlag parameter must be the same as that of $keys.');
        }

        $args = [];

        for ($i = 0; $i < $keysCount; $i++) {
            $args[] = ArrayHelper::getColumn($array, $keys[$i]);
            $args[] = is_array($direction) ? $direction[$i] : $direction;
            $args[] = is_array($sortFlag) ? $sortFlag[$i] : $sortFlag;
        }

        // Add tie-breaker for non-empty arrays
        $tieBreaker = [];
        for ($i = 0; $i < $count; $i++) {
            $tieBreaker[$i] = $i + 1;
        }
        $args[] = $tieBreaker;
        $args[] = SORT_ASC;
        $args[] = SORT_NUMERIC;

        $args[] = &$array;

        // @phpstan-ignore argument.type
        array_multisort(...$args);
    }
