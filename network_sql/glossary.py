"""Source-scoped reporting terms from an operator-managed local JSON file."""
import json
import os
import re
from pathlib import Path


def definitions(kind, catalog, question):
    path = os.getenv("ASSISTANT_GLOSSARY")
    if not path:
        return [], []
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(document, dict):
            raise ValueError
        entries = document.get(kind, [])
        if not isinstance(entries, list):
            raise ValueError
        descriptions, required = [], []
        for entry in entries:
            terms, tables, meaning = entry["terms"], entry["tables"], entry["definition"]
            if not (isinstance(terms, list) and terms and isinstance(tables, list) and tables
                    and isinstance(meaning, str) and meaning.strip()
                    and all(isinstance(s, str) and s.strip() for s in terms + tables)):
                raise ValueError
            if not any(re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", question, re.I)
                       for term in terms):
                continue
            if not set(tables).issubset(catalog):
                raise ValueError
            descriptions.append(f"{terms[0]}: {meaning}")
            required.extend(tables)
        return descriptions, list(dict.fromkeys(required))
    except (OSError, ValueError, TypeError, KeyError):
        raise ValueError("Check ASSISTANT_GLOSSARY and its table names for the selected database.") from None
