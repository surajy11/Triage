"""Web server entry point. Imports all route modules and starts the HTTP server."""
from . import core, customer, help_center, api, admin          # noqa: F401  (importing registers the routes)
from .config import WEB_HOST, WEB_PORT
from .db import init_db
from .seed import seed, seed_demo_orders
from .db import connect


def main():
    init_db()
    conn = connect()
    if seed(conn):
        seed_demo_orders(conn)
        print("[Web] Created the database with sample products, an admin and a demo customer.")
    conn.close()
    core.run(WEB_HOST, WEB_PORT)


if __name__ == "__main__":
    main()
