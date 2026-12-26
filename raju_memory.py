"""Parent-owned, source-linked memory for the companion."""
import unicodedata

SCHEMA = """
CREATE TABLE IF NOT EXISTS companion_memory_settings(
    phone TEXT PRIMARY KEY REFERENCES members(phone) ON DELETE CASCADE,
    enabled INTEGER NOT NULL DEFAULT 0, revision INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS companion_memories(
    id INTEGER PRIMARY KEY, phone TEXT NOT NULL REFERENCES members(phone) ON DELETE CASCADE,
    source INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    kind TEXT NOT NULL, evidence TEXT NOT NULL, expires INTEGER,
    UNIQUE(phone,source,kind,evidence)
);
CREATE TABLE IF NOT EXISTS companion_forgotten(
    phone TEXT NOT NULL REFERENCES members(phone) ON DELETE CASCADE,
    source INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    PRIMARY KEY(phone,source)
);
"""

SEARCH_VARIANTS = (
    ("walk", "sair", "tahal", "chalne", "सैर", "टहल", "चलने"),
    ("knee", "ghutn", "घुटन"),
    ("meal", "khana", "khaana", "खाना", "भोजन"),
)


def settings(db, phone):
    row = db.execute("SELECT enabled,revision FROM companion_memory_settings WHERE phone=?", (phone,)).fetchone()
    return (bool(row["enabled"]), row["revision"]) if row else (False, 0)


def entries(db, phone, now):
    if not settings(db, phone)[0]:
        return []
    return [dict(row) for row in db.execute("""
        SELECT id, source, kind, evidence FROM companion_memories
        WHERE phone=? AND (expires IS NULL OR expires>?) ORDER BY id DESC LIMIT 30
    """, (phone, now))]


def history(db, phone, before, phrases, *, source=None):
    if not settings(db, phone)[0]:
        return []
    terms = set()
    for phrase in phrases[:5]:
        if isinstance(phrase, str):
            phrase = unicodedata.normalize("NFC", phrase).strip().lower()[:80]
            if len(phrase) >= 2:
                terms.add(phrase)
                for variants in SEARCH_VARIANTS:
                    if any(term in phrase for term in variants):
                        terms.update(variants)
    if source is None:
        if not terms:
            return []
        selector = "(" + " OR ".join("instr(lower(m.body),?)>0" for _ in terms) + ")"
        params = sorted(terms)
    else:
        if type(source) is not int or source <= 0 or source >= before:
            return []
        reference = db.execute("""
            SELECT 1 FROM messages WHERE phone=? AND id=? AND NOT EXISTS
            (SELECT 1 FROM companion_forgotten WHERE phone=? AND source=?)
        """, (phone, source, phone, source)).fetchone()
        if not reference:
            return []
        selector = "m.id BETWEEN ? AND ?"
        params = [max(0, source - 4), min(before - 1, source + 4)]
    rows = db.execute(f"""
        SELECT m.id AS source,m.sender AS speaker,m.created AS at,substr(m.body,1,360) AS text
        FROM messages m WHERE m.phone=? AND m.id<? AND m.body!=''
        AND NOT EXISTS (SELECT 1 FROM companion_forgotten f WHERE f.phone=m.phone AND f.source=m.id)
        AND {selector} ORDER BY m.id DESC LIMIT 5
    """, (phone, before, *params)).fetchall()
    return [dict(row) for row in reversed(rows)]


def forget(db, phone, memory_id):
    row = db.execute("SELECT source FROM companion_memories WHERE phone=? AND id=?", (phone, memory_id)).fetchone()
    if not row:
        return False
    db.execute("""
        INSERT OR IGNORE INTO companion_forgotten(phone,source)
        SELECT m.phone,m.id FROM messages m WHERE m.phone=? AND
          (m.id=? OR (m.sender='raju' AND m.id>? AND m.id<COALESCE((
              SELECT min(n.id) FROM messages n WHERE n.phone=m.phone AND n.id>? AND n.sender='you'
          ), m.id+1)))
    """, (phone, row["source"], row["source"], row["source"]))
    db.execute("DELETE FROM companion_memories WHERE phone=? AND source=?", (phone, row["source"]))
    db.execute("UPDATE companion_memory_settings SET revision=revision+1 WHERE phone=?", (phone,))
    return True
