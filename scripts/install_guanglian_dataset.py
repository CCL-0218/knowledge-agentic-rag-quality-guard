"""Explicitly add user's corpus draft to local DB; never modifies existing data."""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db import Base, Session, engine
from app.corpus import load

if __name__ == "__main__":
    Base.metadata.create_all(engine)
    with Session.begin() as db:
        result = load(db)
    print(json.dumps(result, ensure_ascii=False))
