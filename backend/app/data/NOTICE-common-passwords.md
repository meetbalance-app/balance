# The list of common and leaked passwords

`common_passwords.txt.gz` holds the passwords a new Balance password may not be (#2027, read by
`app/core/password_policy.py`). It is read from disk when a password is set; nothing is asked
outside the box.

## The file this notice describes

| Field | Value |
| --- | --- |
| File | `common_passwords.txt.gz` |
| sha256 | `28a6d4ffd4fa12e0e83356816be5dc7a16c21bec624dc7f33c3aee82cc2d6e54` |
| Entries | 46,146 |
| Source | SecLists, `Passwords/Common-Credentials/xato-net-10-million-passwords-1000000.txt` |
| Source commit | `c205c36a445bff37f8e58a9ec829105cd4975c58` |
| Source URL | <https://raw.githubusercontent.com/danielmiessler/SecLists/c205c36a445bff37f8e58a9ec829105cd4975c58/Passwords/Common-Credentials/xato-net-10-million-passwords-1000000.txt> |
| Source sha256 | `424a3e03a17df0a2bc2b3ca749d81b04e79d59cb7aeec8876a5a3f308d0caf51` |
| Downloaded | 4 October 2026 |

The source is the one million most common passwords of Mark Burnett's ten million password
dataset, most common first. Each line was decoded as UTF-8 and lower-cased (Python's
`str.casefold`); a line was kept when it is 12 to 256 characters long, the bounds a Balance password
has, and only its first occurrence was kept, in the source's order. A shorter password is refused
by the length rule before the list is read, so the list holds the most common passwords the rest of
the policy lets through (ASVS 5.0 V6.2.4). The file is gzip at level 9 with no name and no time
stamp, so the same steps give the same bytes.

## Licence

SecLists is distributed under the MIT License:

```
MIT License

Copyright (c) 2018 Daniel Miessler

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

Balance itself is AGPL-3.0; that licence covers the code, not this list, which stays under the
terms above.
