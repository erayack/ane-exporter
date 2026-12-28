"""Create Grafana's initial password once; never overwrite an existing file."""
import os
from pathlib import Path
import secrets
import stat


def ensure_password(path):
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) not in (0o400, 0o600)
                or info.st_nlink != 1 or info.st_size == 0):
            raise SystemExit(f"Refusing {path}: expected a nonempty, regular file without links "
                             "owned by you with mode 400 or 600.")
    else:
        with os.fdopen(fd, "w") as password:
            print(secrets.token_hex(24), file=password)


if __name__ == "__main__":
    ensure_password(Path(".build/admin-password"))
