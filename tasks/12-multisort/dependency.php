    public static function getValue(
        array|object $array,
        array|Closure|float|int|string $key,
        mixed $default = null,
    ): mixed {
        if ($key instanceof Closure) {
            return $key($array, $default);
        }

        if (is_array($key)) {
            if (empty($key)) {
                return $default;
            }
            $lastKey = array_pop($key);
            foreach ($key as $keyPart) {
                $array = self::getRootValue($array, $keyPart, null);
                if (!is_array($array) && !is_object($array)) {
                    return $default;
                }
            }
            return self::getRootValue($array, $lastKey, $default);
        }

        return self::getRootValue($array, $key, $default);
    }

    public static function getColumn(iterable $array, Closure|string $name, bool $keepKeys = true): array
    {
        $result = [];
        if ($keepKeys) {
            foreach ($array as $k => $element) {
                $result[$k] = self::getValue($element, $name);
            }
        } else {
            foreach ($array as $element) {
                $result[] = self::getValue($element, $name);
            }
        }

        return $result;
    }

    private static function getRootValue(mixed $array, float|int|string $key, mixed $default): mixed
    {
        if (is_array($array)) {
            $key = self::normalizeArrayKey($key);
            return array_key_exists($key, $array) ? $array[$key] : $default;
        }

        if (is_object($array)) {
            $key = (string) $key;

            if (str_ends_with($key, '()')) {
                $method = substr($key, 0, -2);
                return $array->$method();
            }

            try {
                return $array::$$key;
            } catch (Throwable) { // @phpstan-ignore catch.neverThrown
                /**
                 * This is expected to fail if the property does not exist, or __get() is not implemented.
                 * It is not reliably possible to check whether a property is accessible beforehand.
                 */
                return $array->$key;
            }
        }

        return $default;
    }

    private static function normalizeArrayKey(mixed $key): string
    {
        // @phpstan-ignore cast.string
        return is_float($key) ? NumericHelper::normalize($key) : (string) $key;
    }
