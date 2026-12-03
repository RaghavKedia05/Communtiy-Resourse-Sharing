"""Production entry point for WSGI servers (PythonAnywhere, gunicorn, waitress).

Requires the SECRET_KEY environment variable (32+ random characters) and HTTPS.
Example:  gunicorn wsgi:application
"""

from app import create_app

application = create_app()
