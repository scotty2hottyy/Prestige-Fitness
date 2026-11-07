"""Prestige Fitness — minimal Flask starter (Issue #6 only).

Business services, database tables, and member/staff routes belong to later issues.
"""

import os

from flask import Flask, render_template


def create_app():
    """Create the demo application without requiring a database."""
    application = Flask(__name__)

    @application.get("/")
    def home():
        return render_template("index.html")

    return application


app = create_app()


if __name__ == "__main__":
    host = os.environ.get("PRESTIGE_HOST", "127.0.0.1")
    port = int(os.environ.get("PRESTIGE_PORT", "5000"))
    app.run(host=host, port=port, debug=False)
