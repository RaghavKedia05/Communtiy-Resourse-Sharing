"""Start the local development server:  python run.py

Runs in DEV_MODE: works without a SECRET_KEY and over plain http://localhost.
For a real deployment, point your WSGI server at wsgi.py instead.
"""

import os

from app import create_app

if __name__ == "__main__":
    app = create_app({"DEV_MODE": True})
    port = int(os.environ.get("PORT", "5000"))
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1", port=port)
