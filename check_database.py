"""Safe connectivity check; initializes missing tables, never prints the URI."""
from database import database_mode, close_pool, DatabaseError

def main():
    import app
    mode=database_mode()
    print('Database mode: '+('Neon PostgreSQL' if mode=='postgres' else 'local SQLite'))
    app.init_db()
    with app.db() as c:
        for table in ('admin_users','admin_sessions','admin_login_limit','incidents') + (('system_settings','incident_evidence') if c.postgres else ()):
            n=c.execute('SELECT COUNT(*) AS n FROM '+table).fetchone()['n']
            print(f'{table}: {n} rows')
    print('Database connection and schema verified.')

if __name__=='__main__':
    try:
        main()
    except DatabaseError as e:
        raise SystemExit(str(e)) from None
    finally:
        close_pool()
