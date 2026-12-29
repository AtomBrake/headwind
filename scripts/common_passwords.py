"""Make services/common_passwords.bin, the passwords that Headwind refuses (services/credentials.password_problem): the most used ones, from
lists of leaked passwords, that are long enough to be allowed otherwise. Give it the lists, most used first, one password in each line:

  python3 scripts/common_passwords.py xato-net-10-million-passwords-1000000.txt Pwdb_top-1000000.txt

Both are in SecLists (https://github.com/danielmiessler/SecLists, Passwords/Common-Credentials, MIT licence). The file holds only the first
bytes of a hash of each password, so the repository has no leaked passwords, and the image no large list."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from services.credentials import COMMON_FILE, MIN_PASSWORD, common_hash  # noqa: E402

FROM_EACH = 10_000


def hashes(paths):
    found = set()
    for path in paths:
        n = 0
        with open(path, encoding='utf-8', errors='replace') as f:
            for line in f:
                word = line.rstrip('\r\n')
                if len(word) < MIN_PASSWORD or not word.isprintable():
                    continue
                found.add(common_hash(word))
                n += 1
                if n == FROM_EACH:
                    break
    return sorted(found)


if __name__ == '__main__':
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    made = hashes(sys.argv[1:])
    with open(COMMON_FILE, 'wb') as out:
        out.write(b''.join(made))
    print(f'{len(made):,} passwords, {os.path.getsize(COMMON_FILE):,} bytes')
