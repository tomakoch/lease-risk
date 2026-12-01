"""Rebuild the small, non-identifying sector extract from the pinned SBA source."""
import argparse
import csv
import gzip
import hashlib
import io
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_SHA256 = "39aa32b71fb5dbb4bfb178c9b3d597c92bb6903622027c2f8360d13e57d0abb2"
SECTORS = {"23", "31", "32", "33", "48", "49"}
FIELDS = ["ApprovalDate", "FirstDisbursementDate", "NaicsCode", "GrossApproval",
          "BusinessType", "ProcessingMethod", "LoanStatus", "ChargeOffDate"]


def sha(path):
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def extract(source, output):
    if sha(source) != SOURCE_SHA256:
        raise ValueError("Unexpected source SHA-256. Use the September 2026 release.")
    with open(source, newline="", encoding="utf-8-sig") as src, output.open("wb") as target:
        with gzip.GzipFile(filename="", fileobj=target, mode="wb", mtime=0) as zipped:
            with io.TextIOWrapper(zipped, encoding="utf-8", newline="") as dest:
                writer = csv.writer(dest, lineterminator="\n")
                writer.writerow(["source_row", *FIELDS])
                for i, row in enumerate(csv.DictReader(src), start=1):
                    if row["NaicsCode"][:2] in SECTORS and row["RevolverStatus"] == "N":
                        writer.writerow([i, *(row[f] for f in FIELDS)])
    print(output, sha(output))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "data/sba_sectors.csv.gz")
    args = parser.parse_args()
    extract(args.source, args.output)
