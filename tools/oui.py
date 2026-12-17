"""Who made a network device: the vendor of a MAC address (BSSID) from the IEEE registry, offline. Standard library only.

The registry is kept in ``oui.tsv.gz`` next to this file, made by ``oui_update.py`` from the public lists of the IEEE Registration Authority
(MA-L, MA-M and MA-S). One line per assignment: the hexadecimal prefix (6, 7 or 9 digits = 24, 28 or 36 bits), a tab, the organisation.

    >>> vendor("aa:bb:cc:dd:ee:ff")        # the name from the registry, None when the prefix is not assigned
    >>> vendor("02:00:00:00:00:01")        # '(local)': a locally administered address has no vendor

An access point often advertises several networks with BSSIDs derived from one address and the "locally administered" bit set; such a BSSID is
reported as ``(local)`` rather than guessed."""
import gzip
import os
import re

#: the registry that ships with the tools
DEFAULT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "oui.tsv.gz")
LOCAL = "(local)"

_cache = {}
_HEX12 = re.compile(r"^[0-9a-f]{12}$")


def load(path=None):
    """The registry as a dict ``{prefix: organisation}``, the prefix in upper case hexadecimal without separators.

    Read once per file and kept; a missing or unreadable file gives an empty registry (so ``vendor()`` answers None) rather than an error.
    Lines starting with ``#`` are comments."""
    path = path or DEFAULT_PATH
    if path not in _cache:
        table = {}
        try:
            with gzip.open(path, "rt", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("#") or "\t" not in line:
                        continue
                    prefix, name = line.rstrip("\n").split("\t", 1)
                    table[prefix] = name
        except (OSError, EOFError):
            pass
        _cache[path] = table
    return _cache[path]


def normalize(mac):
    """``'AA-BB-CC-DD-EE-FF'``, ``'aa:bb:cc:dd:ee:ff'`` or ``'aabbccddeeff'`` as 12 lower case hexadecimal digits; None for anything else."""
    digits = re.sub(r"[:.\-\s]", "", mac or "").lower()
    return digits if _HEX12.match(digits) else None


def vendor(mac, path=None):
    """The organisation that was assigned the prefix of ``mac``, ``'(local)'`` for a locally administered address, None if unknown or malformed.

    The longest assignment wins: a 36-bit (MA-S) block inside a 28-bit (MA-M) one inside a 24-bit (MA-L) one."""
    digits = normalize(mac)
    if digits is None:
        return None
    if int(digits[1], 16) & 2:  # the second least significant bit of the first octet
        return LOCAL
    table = load(path)
    upper = digits.upper()
    for length in (9, 7, 6):
        name = table.get(upper[:length])
        if name:
            return name
    return None
