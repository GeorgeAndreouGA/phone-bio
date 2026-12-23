import os

from . import create_app

os.umask(0o077)  # the database and its journal are readable by the app user only
application = create_app()
