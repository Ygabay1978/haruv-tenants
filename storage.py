"""Private persistence: Neon/Postgres in production; SQLite for local development."""
import os, re, sqlite3, threading
from contextlib import contextmanager

TABLES = ('charging_settings','receipt_copy_recipients','charging_packets','finance_imports','portal_translations','notice_expirations','receipt_revisions','receipts','receipt_sequences','apartments', 'memberships', 'sessions', 'attempts', 'summary', 'email_memberships', 'email_sessions', 'email_challenges', 'presentation', 'notices', 'administrators', 'resident_viewers', 'notice_notifications', 'committee_account', 'dashboard_sessions', 'notice_archives', 'notice_attachments', 'usage_events', 'monitoring_state', 'service_providers', 'regulations', 'notice_reads', 'notice_email_only', 'notice_portal_only', 'receipt_notifications')
SCHEMA = '''
CREATE TABLE IF NOT EXISTS receipt_copy_recipients(apt INTEGER NOT NULL,email TEXT NOT NULL,role TEXT NOT NULL,starts BIGINT NOT NULL,PRIMARY KEY(apt,email,role));
CREATE TABLE IF NOT EXISTS charging_settings(id INTEGER PRIMARY KEY CHECK(id=1), installer_email TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS charging_packets(id TEXT PRIMARY KEY, apt INTEGER NOT NULL, actor TEXT NOT NULL, created BIGINT NOT NULL, state TEXT NOT NULL, step INTEGER NOT NULL, details TEXT NOT NULL, signatures TEXT NOT NULL, template TEXT NOT NULL, template_hash TEXT NOT NULL, final_pdf TEXT NOT NULL, mail_state TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS charging_packets_apt ON charging_packets(apt,created);
CREATE TABLE IF NOT EXISTS finance_imports(id TEXT PRIMARY KEY,source_version TEXT NOT NULL,actor TEXT NOT NULL,at BIGINT NOT NULL,payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS portal_translations(source_hash TEXT PRIMARY KEY,source TEXT NOT NULL,en TEXT NOT NULL,ar TEXT NOT NULL,ru TEXT NOT NULL,updated_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS notice_expirations(notice_id TEXT PRIMARY KEY,expires_on TEXT NOT NULL,expires_at BIGINT NOT NULL);
CREATE INDEX IF NOT EXISTS notice_expiry_time ON notice_expirations(expires_at);

CREATE TABLE IF NOT EXISTS receipt_revisions(id TEXT PRIMARY KEY,receipt_id TEXT NOT NULL,old_source_key TEXT NOT NULL,payload TEXT NOT NULL,pdf TEXT NOT NULL,sha256 TEXT NOT NULL,updated BIGINT NOT NULL,actor TEXT NOT NULL,new_reference TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS receipt_revision_source ON receipt_revisions(old_source_key);
CREATE TABLE IF NOT EXISTS receipt_notifications(receipt_id TEXT PRIMARY KEY,state TEXT NOT NULL,updated BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS receipt_sequences(year INTEGER PRIMARY KEY,last_number INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS receipts(id TEXT PRIMARY KEY,number TEXT NOT NULL UNIQUE,apt INTEGER NOT NULL,kind TEXT NOT NULL CHECK(kind IN ('dues','ev')),source_key TEXT NOT NULL UNIQUE,payload TEXT NOT NULL,pdf TEXT NOT NULL,sha256 TEXT NOT NULL,issued BIGINT NOT NULL);

CREATE TABLE IF NOT EXISTS notice_portal_only(notice_id TEXT NOT NULL,version INTEGER NOT NULL,PRIMARY KEY(notice_id,version));
CREATE TABLE IF NOT EXISTS notice_email_only(notice_id TEXT NOT NULL,version INTEGER NOT NULL,PRIMARY KEY(notice_id,version));
CREATE TABLE IF NOT EXISTS notice_reads(notice_id TEXT NOT NULL,version INTEGER NOT NULL,email TEXT NOT NULL,apt INTEGER NOT NULL,first_seen BIGINT NOT NULL,last_seen BIGINT NOT NULL,PRIMARY KEY(notice_id,version,email,apt));
CREATE TABLE IF NOT EXISTS regulations(id INTEGER PRIMARY KEY CHECK(id=1), content TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS service_providers(id TEXT PRIMARY KEY,name TEXT NOT NULL,category TEXT NOT NULL,phone TEXT NOT NULL,url TEXT NOT NULL,notes TEXT NOT NULL,active INTEGER NOT NULL,version INTEGER NOT NULL,updated BIGINT NOT NULL);

CREATE TABLE IF NOT EXISTS monitoring_state(id INTEGER PRIMARY KEY CHECK(id=1),started BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS usage_events(id TEXT PRIMARY KEY,email TEXT NOT NULL,event TEXT NOT NULL,page TEXT NOT NULL,apt INTEGER,at BIGINT NOT NULL,session_key TEXT NOT NULL,platform TEXT NOT NULL,browser TEXT NOT NULL,schema_version INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS usage_time ON usage_events(at);
CREATE INDEX IF NOT EXISTS usage_session_page ON usage_events(session_key,page,at);

CREATE TABLE IF NOT EXISTS notice_attachments(id TEXT PRIMARY KEY,notice_id TEXT,filename TEXT NOT NULL,mime TEXT NOT NULL,data TEXT NOT NULL,size INTEGER NOT NULL,created BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS dashboard_sessions(digest TEXT PRIMARY KEY,email TEXT NOT NULL,parent_digest TEXT NOT NULL,expires BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS notice_archives(notice_id TEXT PRIMARY KEY,deleted BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS committee_account(id INTEGER PRIMARY KEY CHECK(id=1),email TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS notice_notifications(notice_id TEXT NOT NULL,version INTEGER NOT NULL,state TEXT NOT NULL,recipients INTEGER NOT NULL DEFAULT 0,updated BIGINT NOT NULL,PRIMARY KEY(notice_id,version));
CREATE TABLE IF NOT EXISTS resident_viewers(email TEXT PRIMARY KEY,active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS administrators(email TEXT PRIMARY KEY,active INTEGER NOT NULL DEFAULT 1);

CREATE TABLE IF NOT EXISTS notices(id TEXT PRIMARY KEY,apt INTEGER,audience TEXT NOT NULL CHECK(audience IN ('all','owner','tenant','residents')),kind TEXT NOT NULL CHECK(kind IN ('note','message')),title TEXT NOT NULL,body TEXT NOT NULL,active INTEGER NOT NULL DEFAULT 1,updated BIGINT NOT NULL,version INTEGER NOT NULL DEFAULT 1);

CREATE TABLE IF NOT EXISTS presentation(id INTEGER PRIMARY KEY CHECK(id=1), photo TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS email_memberships(email TEXT NOT NULL, apt INTEGER NOT NULL, role TEXT NOT NULL CHECK(role IN ('owner','tenant')), active INTEGER NOT NULL DEFAULT 1, PRIMARY KEY(email,apt,role));
CREATE TABLE IF NOT EXISTS email_sessions(digest TEXT PRIMARY KEY, email TEXT NOT NULL, expires BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS email_challenges(email TEXT PRIMARY KEY, digest TEXT NOT NULL, nonce TEXT NOT NULL, expires BIGINT NOT NULL, ready INTEGER NOT NULL DEFAULT 0);

CREATE TABLE IF NOT EXISTS apartments(apt INTEGER PRIMARY KEY, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS memberships(phone TEXT NOT NULL, apt INTEGER NOT NULL, role TEXT NOT NULL CHECK(role IN ('owner','tenant')), active INTEGER NOT NULL DEFAULT 1, PRIMARY KEY(phone,apt,role));
CREATE TABLE IF NOT EXISTS sessions(digest TEXT PRIMARY KEY, phone TEXT NOT NULL, expires BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS attempts(key TEXT NOT NULL, at BIGINT NOT NULL);
CREATE INDEX IF NOT EXISTS attempts_time ON attempts(key,at);
CREATE TABLE IF NOT EXISTS summary(id INTEGER PRIMARY KEY CHECK(id=1), html TEXT NOT NULL);
'''
_init_lock = threading.Lock()
_ready_urls = set()

class Database:
    def __init__(self, connection, postgres=False):
        self.connection = connection
        self.postgres = postgres

    def sql(self, statement):
        if not self.postgres: return statement
        statement = statement.replace('?', '%s').replace('group_concat(m.role)', "string_agg(m.role, ',')")
        # Table identifiers are fixed application-owned names, never user inputs.
        return re.sub(r'(?<![.\w])('+'|'.join(TABLES)+r')\b', r'portal.\1', statement)

    def execute(self, statement, values=()):
        return self.connection.execute(self.sql(statement), values)

    def executemany(self, statement, values):
        cursor = self.connection.cursor()
        try: cursor.executemany(self.sql(statement), values)
        finally: cursor.close()

    @contextmanager
    def transaction(self, lock=None):
        if self.postgres:
            with self.connection.transaction():
                if lock is not None:
                    number = int.from_bytes(__import__('hashlib').sha256(lock.encode()).digest()[:8], 'big', signed=True)
                    self.connection.execute('SELECT pg_advisory_xact_lock(%s)', (number,))
                yield self
        else:
            self.connection.execute('BEGIN IMMEDIATE')
            try:
                yield self
                self.connection.commit()
            except BaseException:
                self.connection.rollback()
                raise

    def commit(self): self.connection.commit()
    def rollback(self): self.connection.rollback()
    def close(self): self.connection.close()

    def __enter__(self):
        self._transaction = self.transaction()
        self._transaction.__enter__()
        return self

    def __exit__(self, *args):
        return self._transaction.__exit__(*args)


def migrate_notice_audience(db):
    if db.postgres:
        row=db.connection.execute("""SELECT pg_get_constraintdef(oid) AS definition
            FROM pg_constraint WHERE conrelid='portal.notices'::regclass AND conname='notices_audience_check'""").fetchone()
        if row and "'residents'" not in row['definition']:
            db.connection.execute("ALTER TABLE portal.notices DROP CONSTRAINT notices_audience_check, ADD CONSTRAINT notices_audience_check CHECK (audience IN ('all','owner','tenant','residents'))")
    else:
        c=db.connection
        row=c.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='notices'").fetchone()
        if row and "'residents'" not in row['sql']:
            with db.transaction():
                row=c.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='notices'").fetchone()
                if "'residents'" in row['sql']:return
                c.execute('ALTER TABLE notices RENAME TO notices_legacy')
                c.execute(next(s for s in SCHEMA.split(';') if 'CREATE TABLE IF NOT EXISTS notices(' in s))
                c.execute('INSERT INTO notices SELECT * FROM notices_legacy')
                c.execute('DROP TABLE notices_legacy')

def connect(local_path):
    url = os.environ.get('DATABASE_URL', '').strip()
    if url:
        import psycopg
        from psycopg.rows import dict_row
        from psycopg.conninfo import conninfo_to_dict
        details = conninfo_to_dict(url)
        if details.get('host','').endswith('.neon.tech'):
            details.update(sslmode='verify-full', sslrootcert='/etc/ssl/certs/ca-certificates.crt', channel_binding='require')
        else:
            # Only explicit local test connections may run without TLS.
            if os.environ.get('PORTAL_TEST_DATABASE') != '1':
                details.update(sslmode='verify-full', sslrootcert='/etc/ssl/certs/ca-certificates.crt')
        db = Database(psycopg.connect(**details, row_factory=dict_row, autocommit=True, connect_timeout=15, prepare_threshold=None), True)
        try:
            with _init_lock:
                if url not in _ready_urls:
                    with db.transaction(lock='haruv-schema-v1'):
                        db.connection.execute('CREATE SCHEMA IF NOT EXISTS portal')
                        for statement in SCHEMA.split(';'):
                            if statement.strip(): db.execute(statement)
                        migrate_notice_audience(db)
                    _ready_urls.add(url)
            return db
        except BaseException:
            db.close()
            raise
    if os.environ.get('RENDER'):
        raise RuntimeError('DATABASE_URL must be configured on Render; local storage is disabled')
    c = sqlite3.connect(local_path, timeout=15)
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    db=Database(c)
    migrate_notice_audience(db)
    return db



