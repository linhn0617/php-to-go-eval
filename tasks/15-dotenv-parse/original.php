    public const VARNAME_REGEX = '(?i:_*[A-Z][A-Z0-9_]*+)';
    public const STATE_VARNAME = 0;
    public const STATE_VALUE = 1;

    private string $path;
    private int $cursor;
    private int $lineno;
    private string $data;
    private int $end;
    private array $values = [];
    private array $overriddenValues = [];
    private array $loadedRawVars = [];
    private array $prodEnvs = ['prod'];
    private bool $usePutenv = false;
    private bool $deferPutenv = false;
    private array $pendingPutenv = [];
    private static array $checkedVars = [];

    /**
     * Parses the contents of an .env file.
     *
     * @param string $data The data to be parsed
     * @param string $path The original file name where data where stored (used for more meaningful error messages)
     *
     * @throws FormatException when a file has a syntax error
     */
    public function parse(string $data, string $path = '.env'): array
    {
        $this->path = $path;
        $this->data = str_replace(["\r\n", "\r"], "\n", $data);
        $this->lineno = 1;
        $this->cursor = 0;
        $this->end = \strlen($this->data);
        $state = self::STATE_VARNAME;
        $this->values = [];
        $name = '';

        $loadedVars = self::getLoadedVars();

        $this->skipEmptyLines();

        while ($this->cursor < $this->end) {
            switch ($state) {
                case self::STATE_VARNAME:
                    $name = $this->lexVarname();
                    $state = self::STATE_VALUE;
                    break;

                case self::STATE_VALUE:
                    $this->values[$name] = $this->resolveValue($this->lexValue(), $loadedVars);
                    $state = self::STATE_VARNAME;
                    break;
            }
        }

        if (self::STATE_VALUE === $state) {
            $this->values[$name] = '';
        }

        try {
            return $this->values;
        } finally {
            $this->values = [];
            unset($this->path, $this->cursor, $this->lineno, $this->data, $this->end);
        }
    }

    /**
     * Resolves a raw value by expanding commands, variables, backslash escapes,
     * and restoring literal $ markers.
     */
    private function resolveValue(string $value, array $loadedVars): string
    {
        if (\strlen($value) === strcspn($value, "\$\\\x00")) {
            return $value;
        }

        $resolved = $this->resolveCommands($value, $loadedVars);
        $resolved = $this->resolveVariables($resolved, $loadedVars);
        $resolved = str_replace('\\\\', '\\', $resolved);

        return str_replace("\x00", '$', $resolved);
    }

    private function lexVarname(): string
    {
        // var name + optional export
        if (!preg_match('/(export[ \t]++)?('.self::VARNAME_REGEX.')/A', $this->data, $matches, 0, $this->cursor)) {
            throw $this->createFormatException('Invalid character in variable name');
        }
        $this->moveCursor($matches[0]);

        if ($this->cursor === $this->end || "\n" === $this->data[$this->cursor] || '#' === $this->data[$this->cursor]) {
            if ($matches[1]) {
                throw $this->createFormatException('Unable to unset an environment variable');
            }

            throw $this->createFormatException('Missing = in the environment variable declaration');
        }

        if (' ' === $this->data[$this->cursor] || "\t" === $this->data[$this->cursor]) {
            throw $this->createFormatException('Whitespace characters are not supported after the variable name');
        }

        if ('=' !== $this->data[$this->cursor]) {
            throw $this->createFormatException('Missing = in the environment variable declaration');
        }
        ++$this->cursor;

        return $matches[2];
    }

    private function lexValue(): string
    {
        // as in a shell, "#" starts a comment only after a space, so a single word without quotes can start with "#"
        if (preg_match('/(?!#[^\s\'"]*+[ \t]*+(?:#|$))[ \t]*+(?:#.*)?$/Am', $this->data, $matches, 0, $this->cursor)) {
            $this->moveCursor($matches[0]);
            $this->skipEmptyLines();

            return '';
        }

        if (' ' === $this->data[$this->cursor] || "\t" === $this->data[$this->cursor]) {
            throw $this->createFormatException('Whitespace are not supported before the value');
        }

        $v = '';

        do {
            if ("'" === $this->data[$this->cursor]) {
                if (false === $quote = strpos($this->data, "'", $this->cursor + 1)) {
                    $this->cursor = $this->end;

                    throw $this->createFormatException('Missing quote to end the value');
                }

                $len = $quote - $this->cursor;

                // In single-quoted strings, $ is literal and \ has no special meaning.
                // Double backslashes so they survive the unescape in resolveValue(),
                // and mark $ as \x00 so it's not treated as a variable reference.
                $v = $this->appendSegment($v, str_replace(['\\', '$'], ['\\\\', "\x00"], substr($this->data, 1 + $this->cursor, $len - 1)));
                $this->lineno += substr_count($this->data, "\n", $this->cursor, $len);
                $this->cursor += 1 + $len;
            } elseif ('"' === $this->data[$this->cursor]) {
                $start = ++$this->cursor;
                $quote = $start;

                while (false !== $quote = strpos($this->data, '"', $quote)) {
                    $backslashes = 0;
                    while ($quote - $backslashes > $start && '\\' === $this->data[$quote - $backslashes - 1]) {
                        ++$backslashes;
                    }

                    if (0 === $backslashes % 2) {
                        break;
                    }

                    ++$quote;
                }

                if (false === $quote) {
                    $this->cursor = $this->end;

                    throw $this->createFormatException('Missing quote to end the value');
                }

                $value = substr($this->data, $start, $quote - $start);
                $this->cursor = $quote + 1;
                $this->lineno += substr_count($value, "\n");
                $value = strtr($value, ['\\\\' => '\\\\', '\\"' => '"', '\r' => "\r", '\n' => "\n"]);
                // Mark escaped $ (\$) as \x00 so it's treated as literal
                $v = $this->appendSegment($v, $this->protectEscapedDollars($value));
            } else {
                $length = strcspn($this->data, "\n\"'\\\$ \t#", $this->cursor);
                $value = $length ? substr($this->data, $this->cursor, $length) : '';
                $this->cursor += $length;
                $prevChr = $this->data[$this->cursor - 1];
                while ($this->cursor < $this->end && !\in_array($this->data[$this->cursor], ["\n", '"', "'"], true) && !((' ' === $prevChr || "\t" === $prevChr) && '#' === $this->data[$this->cursor])) {
                    if ('\\' === $this->data[$this->cursor] && isset($this->data[$this->cursor + 1]) && \in_array($this->data[$this->cursor + 1], ['"', "'", '\\'], true)) {
                        // read both backslashes of an escaped one, so that the second one doesn't escape a quote
                        $value .= '\\' === $this->data[++$this->cursor] ? '\\' : '';
                    }

                    $value .= $prevChr = $this->data[$this->cursor];

                    if ('$' === $this->data[$this->cursor] && isset($this->data[$this->cursor + 1]) && '(' === $this->data[$this->cursor + 1]) {
                        ++$this->cursor;
                        $value .= '('.$this->lexNestedExpression().')';
                    }

                    ++$this->cursor;
                }
                $value = rtrim($value);
                $resolvedValue = $this->protectEscapedDollars($value);

                if ($resolvedValue === $value && preg_match('/\s+/', $value) && !str_contains($value, '$')) {
                    throw $this->createFormatException('A value containing spaces must be surrounded by quotes');
                }

                $v = $this->appendSegment($v, $resolvedValue);

                if ($this->cursor < $this->end && '#' === $this->data[$this->cursor]) {
                    break;
                }
            }
        } while ($this->cursor < $this->end && "\n" !== $this->data[$this->cursor]);

        $this->skipEmptyLines();

        return $v;
    }

    /**
     * Appends a quoted or unquoted segment to a raw value, keeping the variable
     * reference that ends the value apart from the text that starts the segment.
     */
    private function appendSegment(string $value, string $segment): string
    {
        if ('' === $segment || !str_contains($value, '$')) {
            return $value.$segment;
        }

        // leave the content of an unfinished $(...) or ${...} as is
        foreach (['(' => ')', '{' => '}'] as $open => $close) {
            if (false !== ($pos = strpos($value, '$'.$open)) && substr_count($value, $open, $pos) > substr_count($value, $close, $pos)) {
                return $value.$segment;
            }
        }

        // "$FOO"bar → ${FOO}bar
        $value = preg_replace('/\$('.self::VARNAME_REGEX.')$/D', '${$1}', $value);

        // "$"FOO → literal $ followed by FOO
        if (str_ends_with($value, '$') && preg_match('/[A-Z_{(]/Ai', $segment)) {
            $value = substr($value, 0, -1)."\x00";
        }

        return $value.$segment;
    }

    /**
     * Converts \$ (escaped dollar) to \x00 (literal marker), handling
     * even/odd backslash counts correctly: \$ → \x00, \\$ → \\$ (unchanged).
     */
    private function protectEscapedDollars(string $value): string
    {
        if (!str_contains($value, '$')) {
            return $value;
        }

        return preg_replace_callback('/\\\\+\$/', static function ($m) {
            $bs = substr($m[0], 0, -1);
            if (1 === \strlen($bs) % 2) {
                return substr($bs, 0, -1)."\x00";
            }

            return $m[0];
        }, $value);
    }

    private function lexNestedExpression(): string
    {
        ++$this->cursor;
        $value = '';

        while ($this->cursor < $this->end && "\n" !== $this->data[$this->cursor] && ')' !== $this->data[$this->cursor]) {
            $value .= $this->data[$this->cursor];

            if ('(' === $this->data[$this->cursor]) {
                $value .= $this->lexNestedExpression().')';
            }

            ++$this->cursor;
        }

        if ($this->cursor === $this->end || "\n" === $this->data[$this->cursor]) {
            throw $this->createFormatException('Missing closing parenthesis.');
        }

        return $value;
    }

    private function skipEmptyLines(): void
    {
        if (preg_match('/(?:\s*+(?:#[^\n]*+)?+)++/A', $this->data, $match, 0, $this->cursor)) {
            $this->moveCursor($match[0]);
        }
    }

    private function resolveCommands(string $value, array $loadedVars): string
    {
        if (!str_contains($value, '$(')) {
            return $value;
        }

        $regex = '/
            (?<!\\\\)
            (?P<backslashes>\\\\*) # escaped with a backslash?
            \$
            (?<cmd>
                \(                # require opening parenthesis
                ([^()]|\g<cmd>)+  # allow any number of non-parens, or balanced parens (by nesting the <cmd> expression recursively)
                \)                # require closing paren
            )
        /x';

        return preg_replace_callback($regex, function ($matches) use ($loadedVars) {
            if (1 === \strlen($matches['backslashes']) % 2) {
                return substr($matches[0], 1);
            }

            if ('\\' === \DIRECTORY_SEPARATOR) {
                throw new \LogicException('Resolving commands is not supported on Windows.');
            }

            if (!class_exists(Process::class)) {
                throw new \LogicException('Resolving commands requires the Symfony Process component. Try running "composer require symfony/process".');
            }

            $process = Process::fromShellCommandline('echo $'.$matches['cmd']);

            $env = [];
            foreach ($this->values as $name => $value) {
                if (isset($loadedVars[$name]) || null === $this->getExternalValue($name, $loadedVars)) {
                    $env[$name] = $value;
                }
            }
            $process->setEnv($env);

            try {
                $process->mustRun();
            } catch (ProcessException) {
                throw $this->createFormatException(\sprintf('Issue expanding a command (%s)', $process->getErrorOutput()));
            }

            return $matches['backslashes'].rtrim($process->getOutput(), "\n\r");
        }, $value);
    }

    private function resolveVariables(string $value, array $loadedVars, array $rawVars = [], ?string $onlyVar = null): string
    {
        if (!str_contains($value, '$')) {
            return $value;
        }

        $regex = '/
            (?<!\\\\)
            (?P<backslashes>\\\\*)             # escaped with a backslash?
            \$
            (?!\()                             # no opening parenthesis
            (?P<opening_brace>\{)?             # optional brace
            (?:
                (?P<name>'.self::VARNAME_REGEX.')  # var name
                (?P<default_value>:[-=](?:         # optional default value
                    (?P<nested>\$\{(?:(?&nested)|\$(?!\{)|[^\}$])*+\}) # with balanced braces around the variables in it
                    |[^\}]
                )*+)?
                (?P<closing_brace>\})?             # optional closing brace
                |(?P<literal>(?=\$\{?'.self::VARNAME_REGEX.')) # or another reference, which makes this $ a literal one
            )?
        /x';

        return preg_replace_callback($regex, function ($matches) use ($loadedVars, $rawVars, $onlyVar) {
            // odd number of backslashes means the $ character is escaped
            if (1 === \strlen($matches['backslashes']) % 2) {
                return substr($matches[0], 1);
            }

            // unescaped $ not followed by variable name
            if ('' === ($matches['name'] ?? '')) {
                return isset($matches['literal']) ? str_replace('$', "\x00", $matches[0]) : $matches[0];
            }

            if ('{' === $matches['opening_brace'] && !isset($matches['closing_brace'])) {
                throw $this->createFormatException('Unclosed braces on variable expansion');
            }

            $name = $matches['name'];

            if (null !== $onlyVar && $name !== $onlyVar) {
                // the braces keep the name apart from the text that follows
                return $matches['backslashes'].'${'.$name.($matches['default_value'] ?? '').'}'.($matches['opening_brace'] ? '' : $matches['closing_brace'] ?? '');
            }

            $isRaw = false;
            if (isset($loadedVars[$name]) && isset($this->values[$name])) {
                $value = $this->values[$name];
            } elseif (null !== $externalValue = $this->getExternalValue($name, $loadedVars)) {
                $value = $externalValue;
                $isRaw = isset($rawVars[$name]);
            } elseif (isset($this->values[$name])) {
                $value = $this->values[$name];
            } else {
                $value = (string) getenv($name, str_starts_with($name, 'HTTP_'));
                $isRaw = isset($rawVars[$name]);
            }

            if ('' !== $value && !$isRaw) {
                // unlike the raw values of the vars being loaded, resolved values and external ones are not escaped yet
                $value = str_replace(['\\', '$'], ['\\\\', "\x00"], $value);
            } elseif ($isRaw) {
                // keep the $ that ends a raw value apart from the text that follows the reference
                $value = preg_replace(['/\$('.self::VARNAME_REGEX.')$/D', '/\$$/D'], ['${$1}', "\x00"], $value);
            }

            if ('' === $value && isset($matches['default_value']) && '' !== $matches['default_value']) {
                $unsupportedChars = strpbrk($matches['default_value'], '\'"{$');
                if (false !== $unsupportedChars) {
                    throw $this->createFormatException(\sprintf('Unsupported character "%s" found in the default value of variable "$%s".', $unsupportedChars[0], $name));
                }

                $value = substr($matches['default_value'], 2);

                if ('=' === $matches['default_value'][1]) {
                    $this->values[$name] = str_replace(["\x00", '\\\\'], ['$', '\\'], $value);
                }
            }

            if (!$matches['opening_brace'] && isset($matches['closing_brace'])) {
                $value .= '}';
            }

            return $matches['backslashes'].$value;
        }, $value);
    }

    private function moveCursor(string $text): void
    {
        $this->cursor += \strlen($text);
        $this->lineno += substr_count($text, "\n");
    }

    private function createFormatException(string $message): FormatException
    {
        return new FormatException($message, new FormatExceptionContext($this->data, $this->path, $this->lineno, $this->cursor));
    }

    /**
     * Returns the value that a var already has in the environment, or null when it has none.
     *
     * Web servers pass request headers as HTTP_* vars, which some SAPIs also expose in $_ENV and getenv():
     * for these names, only the env of the process and the values loaded by Dotenv are read.
     */
    private function getExternalValue(string $name, array $loadedVars): mixed
    {
        if (!str_starts_with($name, 'HTTP_')) {
            return $_ENV[$name] ?? $_SERVER[$name] ?? null;
        }

        if (isset($loadedVars[$name])) {
            return $_ENV[$name] ?? null;
        }

        // "composer dump-env" defines a getenv() function in this namespace that returns a placeholder for every name, so the native one is called by its string name
        return false !== ($value = ('getenv')($name, true)) ? $value : null;
    }

    /**
     * Returns the names listed in SYMFONY_DOTENV_VARS.
     *
     * This list can come from the env of the process, and $_ENV can contain request headers.
     * Until Dotenv defines them, the HTTP_* vars of the list get their value from the env of the process.
     */
    private static function getLoadedVars(): array
    {
        $loadedVars = array_flip(explode(',', $_SERVER['SYMFONY_DOTENV_VARS'] ?? $_ENV['SYMFONY_DOTENV_VARS'] ?? ''));
        unset($loadedVars['']);

        foreach (array_diff_key($loadedVars, self::$checkedVars) as $name => $_) {
            self::$checkedVars[$name] = true;

            if (str_starts_with($name, 'HTTP_')) {
                if (false !== $value = getenv($name, true)) {
                    $_ENV[$name] = $value;
                } else {
                    unset($_ENV[$name]);
                }
            }
        }

        return $loadedVars;
    }
