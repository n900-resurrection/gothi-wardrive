#!/usr/bin/env python3
"""Rebuild oui.tsv.gz, the offline list of vendors of MAC addresses, from the public registry of the IEEE Registration Authority.

    python3 -I tools/oui_update.py                 # downloads into a new temporary directory and rewrites tools/oui.tsv.gz
    python3 -I tools/oui_update.py --from DIR      # uses oui.csv, mam.csv and oui36.csv already in DIR (nothing is downloaded)

Only this script goes to the internet, and only for the three public lists; nothing about you or your data is sent. The downloaded files are
treated as untrusted data: they land in a directory of their own and are only parsed as CSV, never run. Run it rarely (the registry grows by
a few hundred lines a month)."""
import argparse
import csv
import gzip
import os
import re
import shutil
import sys
import tempfile
import urllib.request
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCES = [("oui.csv", "https://standards-oui.ieee.org/oui/oui.csv", 6),
           ("mam.csv", "https://standards-oui.ieee.org/oui28/mam.csv", 7),
           ("oui36.csv", "https://standards-oui.ieee.org/oui36/oui36.csv", 9)]


def clean(name):
    """One line of printable text: control characters out, runs of blanks squeezed."""
    return re.sub(r"\s+", " ", "".join(c for c in name if c.isprintable() or c.isspace())).strip()


def parse(path, digits):
    """The ``(prefix, organisation)`` pairs of one IEEE csv (columns Registry, Assignment, Organization Name, Organization Address).

    Rows whose assignment is not ``digits`` hexadecimal digits are dropped, so a damaged file cannot put a wrong prefix into the list."""
    rows = []
    with open(path, newline="", encoding="utf-8", errors="replace") as f:
        reader = csv.reader(f)
        next(reader, None)  # the header
        for row in reader:
            if len(row) < 3:
                continue
            prefix, name = row[1].strip().upper(), clean(row[2])
            if re.fullmatch(r"[0-9A-F]{%d}" % digits, prefix) and name:
                rows.append((prefix, name))
    return rows


def build(directory, out):
    """Write ``out`` (gzip, sorted, with a comment line telling the date) from the csv files in ``directory``. Returns the number of entries."""
    table = {}
    for filename, _, digits in SOURCES:
        for prefix, name in parse(os.path.join(directory, filename), digits):
            table[prefix] = name
    if len(table) < 10000:
        raise ValueError("only %d entries, the lists look damaged; %s is left as it was" % (len(table), out))
    tmp = out + ".part"
    with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=9) as f:
        f.write("# IEEE Registration Authority (MA-L, MA-M, MA-S), built %s by oui_update.py\n" % date.today().isoformat())
        for prefix in sorted(table):
            f.write("%s\t%s\n" % (prefix, table[prefix]))
    os.replace(tmp, out)
    return len(table)


def download(directory):
    for filename, url, _ in SOURCES:
        print("downloading", url, file=sys.stderr)
        req = urllib.request.Request(url, headers={"User-Agent": "gothi-wardrive-tools"})
        with urllib.request.urlopen(req, timeout=60) as r, open(os.path.join(directory, filename), "wb") as f:
            shutil.copyfileobj(r, f)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--from", dest="source", metavar="DIR", help="use the csv files already in DIR instead of downloading")
    ap.add_argument("-o", "--output", default=os.path.join(HERE, "oui.tsv.gz"))
    a = ap.parse_args(argv)
    try:
        if a.source:
            n = build(a.source, a.output)
        else:
            with tempfile.TemporaryDirectory() as tmp:
                download(tmp)
                n = build(tmp, a.output)
    except (OSError, ValueError) as e:
        sys.exit("error: %s" % e)
    print("%d entries -> %s (%d bytes)" % (n, a.output, os.path.getsize(a.output)))


if __name__ == "__main__":
    main()
