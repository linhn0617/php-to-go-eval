    /**
     * Parse a query string into an associative array.
     *
     * If multiple values are found for the same key, the value of that
     * key-value pair becomes an array. This function does not parse nested PHP
     * style arrays into an associative array. For example, `foo[a]=1&foo[b]=2`
     * will be parsed into `['foo[a]' => '1', 'foo[b]' => '2']`.
     *
     * @param string   $str         Query string to parse
     * @param int|bool $urlEncoding How the query string is encoded
     */
    public static function parse(string $str, $urlEncoding = true): array
    {
        $result = [];

        if ($str === '') {
            return $result;
        }

        if ($urlEncoding === true) {
            $decoder = function (string $value): string {
                return \rawurldecode(str_replace('+', ' ', $value));
            };
        } elseif ($urlEncoding === PHP_QUERY_RFC3986) {
            $decoder = static function (string $value): string {
                return \rawurldecode($value);
            };
        } elseif ($urlEncoding === PHP_QUERY_RFC1738) {
            $decoder = static function (string $value): string {
                return \urldecode($value);
            };
        } else {
            $decoder = function (string $str): string {
                return $str;
            };
        }

        foreach (explode('&', $str) as $kvp) {
            $parts = explode('=', $kvp, 2);
            $key = $decoder($parts[0]);
            $value = isset($parts[1]) ? $decoder($parts[1]) : null;
            if (!array_key_exists($key, $result)) {
                $result[$key] = $value;
            } else {
                if (!is_array($result[$key])) {
                    $result[$key] = [$result[$key]];
                }
                $result[$key][] = $value;
            }
        }

        return $result;
    }
