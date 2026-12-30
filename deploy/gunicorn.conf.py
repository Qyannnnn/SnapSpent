# gunicorn settings for a t3.micro (2 vCPU, 1 GiB RAM).
# 3 sync workers: OCR is CPU-bound, so more workers than this only add queueing and RAM.
bind = "127.0.0.1:8000"
workers = 3
worker_class = "sync"
timeout = 60
graceful_timeout = 25          # finish in-flight OCR within the ALB's 30 s deregistration delay
keepalive = 5
max_requests = 1000            # recycle workers now and then to keep memory flat
max_requests_jitter = 100
accesslog = "/var/log/snapspent/access.log"
errorlog = "/var/log/snapspent/error.log"
loglevel = "info"
access_log_format = '%(h)s "%(r)s" %(s)s %(b)s %(M)sms "%(a)s"'
