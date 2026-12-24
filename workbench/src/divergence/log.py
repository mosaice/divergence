"""日志：进度只走 stderr；stdout 留给结果（--json 时可管道给 jq）。"""
import sys


class Logger(object):
    def __init__(self, quiet=False, stream=None):
        self.quiet = quiet
        self.stream = stream or sys.stderr

    def info(self, msg):
        if self.quiet:
            return
        self.stream.write(msg.rstrip("\n") + "\n")
        self.stream.flush()

    def out(self, msg):
        sys.stdout.write(msg if msg.endswith("\n") else msg + "\n")


QUIET = Logger(quiet=True)
