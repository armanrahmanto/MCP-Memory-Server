"""Trusted offline versioning for project-scoped coding knowledge."""
from contextlib import closing
from extensions.knowledge import identifier,CATEGORIES

class KnowledgeVersions:
    def __init__(self,catalog):
        self.catalog=catalog
        with closing(catalog.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS coding_revision(
                scope TEXT NOT NULL, claim TEXT NOT NULL, event TEXT NOT NULL,
                old_category TEXT NOT NULL, old_summary TEXT NOT NULL,
                old_reference TEXT NOT NULL, new_category TEXT NOT NULL,
                new_summary TEXT NOT NULL, new_reference TEXT NOT NULL,
                reviewer TEXT NOT NULL, PRIMARY KEY(scope,claim,event))""")

    def supersede(self,project,claim,event,*,expected_reference,category,summary,reference,reviewer):
        """Operator must independently review replacement evidence.
        Compare-and-swap on a unique reference prevents stale updates.
        Shared scopes and revoked knowledge are intentionally excluded.
        """
        scope="project/"+identifier(project)
        identifier(event)
        identifier(reviewer)
        if category not in CATEGORIES:
            raise ValueError("Invalid category")
        for value,limit in ((claim,256),(summary,2048),(reference,512),(expected_reference,512)):
            if not isinstance(value,str) or not value.strip() or len(value.encode())>limit:
                raise ValueError("Invalid revision field")
        if reference==expected_reference:
            raise ValueError("New evidence reference required")
        with closing(self.catalog.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            old=db.execute("""SELECT old_reference,new_category,new_summary,new_reference,reviewer
                FROM coding_revision WHERE scope=? AND claim=? AND event=?""",(scope,claim,event)).fetchone()
            payload=(expected_reference,category,summary,reference,reviewer)
            if old is not None:
                if old!=payload:
                    raise ValueError("Revision event collision")
                return False
            if not db.execute("SELECT 1 FROM coding_profile_pair WHERE project=?",(project,)).fetchone():
                raise PermissionError("Unconfigured project")
            row=db.execute("""SELECT id,category,summary,reference,active FROM coding_knowledge
                WHERE scope=? AND claim=?""",(scope,claim)).fetchone()
            if row is None or row[4]!=1 or row[3]!=expected_reference:
                raise ValueError("Stale reference or inactive claim")
            if db.execute("""SELECT 1 FROM coding_revision WHERE scope=? AND claim=?
                AND (old_reference=? OR new_reference=?)""",(scope,claim,reference,reference)).fetchone():
                raise ValueError("Previously used evidence reference")
            db.execute("INSERT INTO coding_revision VALUES(?,?,?,?,?,?,?,?,?,?)",
                       (scope,claim,event,*row[1:4],category,summary,reference,reviewer))
            # FTS5 external-content index requires explicit removal of old tokens.
            db.execute("INSERT INTO coding_fts(coding_fts,rowid,claim,summary,category) VALUES('delete',?,?,?,?)",
                       (row[0],claim,row[2],row[1]))
            db.execute("UPDATE coding_knowledge SET category=?,summary=?,reference=? WHERE id=?",
                       (category,summary,reference,row[0]))
            db.execute("INSERT INTO coding_fts(rowid,claim,summary,category) VALUES(?,?,?,?)",
                       (row[0],claim,summary,category))
            return True

    def history(self,project,claim,*,limit=50):
        scope="project/"+identifier(project)
        if type(limit) is not int or not 1<=limit<=100:
            raise ValueError("Invalid history limit")
        with closing(self.catalog.connect()) as db:
            rows=db.execute("""SELECT event,old_category,old_summary,old_reference,
                new_category,new_summary,new_reference,reviewer FROM coding_revision
                WHERE scope=? AND claim=? ORDER BY rowid DESC LIMIT ?""",(scope,claim,limit)).fetchall()
        keys=("event","old_category","old_summary","old_reference","new_category","new_summary","new_reference","reviewer")
        return [dict(zip(keys,row)) for row in rows]
