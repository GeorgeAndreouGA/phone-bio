bind = "0.0.0.0:8000"  # inside the container; compose publishes it on 127.0.0.1 only
workers = 2
worker_class = "gthread"
threads = 4
timeout = 60
graceful_timeout = 10
worker_tmp_dir = "/dev/shm"
control_socket_disable = True
umask = 0o077
preload_app = True  # keep: all workers must share one password hash, or sessions break

limit_request_line = 4094
limit_request_fields = 50
limit_request_field_size = 8190

accesslog = "-"
errorlog = "-"
# %({x-real-ip}i)s is the visitor address nginx reports.
access_log_format = '%({x-real-ip}i)s "%(r)s" %(s)s %(b)s %(M)sms'
