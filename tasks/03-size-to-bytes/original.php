    /**
     * @var array<int, array<string, int>>
     */
    private const FILESYSTEM_SIZE_POSTFIXES = [
        3 => [
            'KiB' => 1024,
            'MiB' => 1048576,
            'GiB' => 1073741824,
            'TiB' => 1099511627776,
            'PiB' => 1125899906842624,
        ],
        2 => [
            'kB' => 1000,
            'MB' => 1000000,
            'GB' => 1000000000,
            'TB' => 1000000000000,
            'PB' => 1000000000000000,
        ],
        1 => [
            'k' => 1024,
            'K' => 1024,
            'm' => 1048576,
            'M' => 1048576,
            'g' => 1073741824,
            'G' => 1073741824,
            't' => 1099511627776,
            'T' => 1099511627776,
            'p' => 1125899906842624,
            'P' => 1125899906842624,
        ],
    ];

    public static function convertHumanReadableSizeToBytes(string $string): int
    {
        if (is_numeric($string)) {
            return (int) $string;
        }

        foreach (self::FILESYSTEM_SIZE_POSTFIXES as $postfixLength => $postfixes) {
            $postfix = substr($string, -$postfixLength);
            if ($postfix === '' || preg_match('/\\d/', $postfix) === 1) {
                continue;
            }

            $numericPart = substr($string, 0, -$postfixLength);
            if (!is_numeric($numericPart)) {
                throw new InvalidArgumentException("Incorrect input string: $string");
            }

            $postfixMultiplier = $postfixes[$postfix] ?? null;
            if ($postfixMultiplier === null) {
                throw new InvalidArgumentException("Not supported postfix '$postfix' in input string: $string");
            }

            return (int) ((float) $numericPart * $postfixMultiplier);
        }

        throw new InvalidArgumentException("Incorrect input string: $string");
    }
