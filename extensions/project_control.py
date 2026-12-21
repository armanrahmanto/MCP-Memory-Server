"""Trusted project execution policy; no remote administrative exposure."""
from contextlib import closing
from extensions.knowledge import identifier

class ProjectControl:
    def __init__(self, queue):
        self.queue = queue
        with closing(queue._connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS project_control(
                project TEXT PRIMARY KEY, state TEXT NOT NULL
                CHECK(state IN ('running','paused','stopped')))""")

    def register(self, project):
        identifier(project)
        with closing(self.queue._connect()) as db, db:
            return bool(db.execute("INSERT OR IGNORE INTO project_control VALUES(?,'stopped')",
                                   (project,)).rowcount)

    def set_state(self, project, state):
        identifier(project)
        if state not in ('running','paused','stopped'):
            raise ValueError("Invalid project state")
        with closing(self.queue._connect()) as db, db:
            if not db.execute("UPDATE project_control SET state=? WHERE project=?",
                              (state,project)).rowcount:
                raise ValueError("Unregistered controlled project")

    def state(self, project):
        identifier(project)
        with closing(self.queue._connect()) as db:
            row = db.execute("SELECT state FROM project_control WHERE project=?",
                             (project,)).fetchone()
            return row[0] if row else None
