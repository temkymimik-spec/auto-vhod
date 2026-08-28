import argparse
import sys

import config
from session_utils import session_bytes_to_string, str_to_export_str


def main():
    p = argparse.ArgumentParser(description="Конвертация .session файла в env-строку")
    p.add_argument("session_path", help="Путь к .session файлу")
    args = p.parse_args()

    if not config.API_ID or not config.API_HASH:
        print("Задай API_ID и API_HASH в .env", file=sys.stderr)
        sys.exit(1)

    with open(args.session_path, "rb") as f:
        data = f.read()
    s = session_bytes_to_string(data, config.API_ID, config.API_HASH)
    export = str_to_export_str(s)
    print("SESSION_STRING=" + export)


if __name__ == "__main__":
    main()
