import errno
import os
import sys

from pyarch.cli.app import app


def main() -> None:
    try:
        try:
            app()
        finally:
            sys.stdout.flush()
    except OSError as error:
        if not is_closed_pipe(error):
            raise
        # The reader (e.g. `| head`) went away. Python flushes stdout again at
        # exit, so point it at devnull to avoid a second error.
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        raise SystemExit(1) from None


def is_closed_pipe(error: OSError) -> bool:
    # Windows reports a closed pipe on write as EINVAL instead of EPIPE.
    return isinstance(error, BrokenPipeError) or (
        sys.platform == "win32" and error.errno == errno.EINVAL
    )


if __name__ == "__main__":
    main()
