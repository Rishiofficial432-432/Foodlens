import argparse
from pathlib import Path

from foodlens.additives import import_additives
from foodlens.database import Base, SessionLocal, engine


def main() -> None:
    parser = argparse.ArgumentParser(description="Import normalized additive reference data")
    parser.add_argument("path", type=Path)
    parser.add_argument("--format", choices=("json", "csv"))
    args = parser.parse_args()
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as session:
        count = import_additives(session, args.path, args.format)
    print(f"Imported {count} additive records from {args.path}")


if __name__ == "__main__":
    main()
