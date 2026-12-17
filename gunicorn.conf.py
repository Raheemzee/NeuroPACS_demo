# gunicorn reads this file automatically when the PACS is started with `gunicorn app:app`
# (Render's default start command for Python). `python app.py` doesn't need it.
#
# One process with threads: the PACS keeps opened studies in memory and runs a single dataset
# scanner, so several processes would multiply memory use (beyond the 2 GB plan) and repeat that
# work. The app sets itself up on the first request in the worker, so --preload is fine too.
import os

workers = 1
worker_class = "gthread"
threads = int(os.environ.get("NEUROMPR_THREADS", "8"))
timeout = 300                 # large uploads and the first 3D load of a study can take a while
graceful_timeout = 10
keepalive = 5
bind = [f"0.0.0.0:{os.environ.get('PORT', '10000')}"]
accesslog = "-"
