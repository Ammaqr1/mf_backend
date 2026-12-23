import argparse
import getpass
import json
from pathlib import Path

import casparser

DEFAULT_PDF = Path("/home/ammar/Downloads/SIMY cas_unlocked.pdf")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Parse a CAS PDF and print its extracted details as JSON."
    )
    parser.add_argument(
        "pdf",
        type=Path,
        nargs="?",
        default=DEFAULT_PDF,
        help=f"Path to the CAS PDF (default: {DEFAULT_PDF})",
    )
    parser.add_argument(
        "--password",
        help="CAS PDF password (prompted securely if omitted)",
    )
    args = parser.parse_args()

    if not args.pdf.is_file():
        parser.error(f"PDF file not found: {args.pdf}")

    password = args.password
    if password is None:
        password = getpass.getpass("CAS PDF password (leave blank if unencrypted): ")

    parsed_json = casparser.read_cas_pdf(
        str(args.pdf),
        password,
        output="json",
    )
    print(json.dumps(json.loads(parsed_json), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
