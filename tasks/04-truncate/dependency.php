	/**
	 * Invokes internal PHP function with own error handler.
	 * @param  callable-string  $function
	 * @param  list<mixed>  $args
	 * @param  callable(string, int): (bool|void|null)  $onError
	 */
	public static function invokeSafe(string $function, array $args, callable $onError): mixed
	{
		$prev = set_error_handler(
			function (int $severity, string $message, string $file, int $line) use ($onError, &$prev, $function): bool {
				if ($file === __FILE__) {
					$msg = ini_get('html_errors')
						? Html::htmlToText($message)
						: $message;
					$msg = (string) preg_replace("#^$function\\(.*?\\): #", '', $msg);
					if ($onError($msg, $severity) !== false) {
						return true;
					}
				}

				return $prev ? $prev(...func_get_args()) !== false : false;
			},
		);

		try {
			return $function(...$args);
		} finally {
			restore_error_handler();
		}
	}
