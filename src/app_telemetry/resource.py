"""Resource labels adapted from Yash Balar's Application resource detector."""

import os
import re
import socket
import uuid
from functools import lru_cache
from pathlib import Path

from opentelemetry.sdk.resources import Resource, ResourceDetector

from . import __version__


@lru_cache(maxsize=1)
def worker_instance_id(pid: int) -> str:
    return uuid.uuid4().hex


def instance_id() -> str:
    try:
        match = re.search(r"pod([0-9a-f_-]{36})", Path("/proc/self/cgroup").read_text())
        if match:
            return match.group(1).replace("_", "-")
    except OSError:
        pass
    return os.getenv("HOSTNAME") or socket.gethostname() or worker_instance_id(os.getpid())


class AppResourceDetector(ResourceDetector):
    def detect(self) -> Resource:
        return Resource(
            {
                "deployment.environment": os.getenv("APP_TELEMETRY_ENVIRONMENT", "local"),
                "app.instance.id": instance_id(),
                "service.instance.id": worker_instance_id(os.getpid()),
                "app.telemetry.version": __version__,
            }
        )
