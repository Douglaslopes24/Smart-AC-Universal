"""``python -m backend.workers <serviço>``"""

import importlib
import sys

WORKERS = {
    "monitor": ("backend.workers.monitor", "MonitorWorker"),
    "cameras": ("backend.cameras.supervisor", "CameraSupervisor"),
    "recorder": ("backend.recorder.worker", "RecorderWorker"),
    "vision": ("backend.detection.worker", "VisionWorker"),
    "engine": ("backend.behavior.worker", "EngineWorker"),
    "integrations": ("backend.integrations.worker", "IntegrationsWorker"),
    "notifier": ("backend.notifications.worker", "NotifierWorker"),
}


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in WORKERS:
        print(f"Uso: python -m backend.workers <{'|'.join(WORKERS)}>", file=sys.stderr)
        return 2
    module, name = WORKERS[sys.argv[1]]
    from backend.workers.base import run_worker

    # Cada serviço importa somente o que precisa: o recorder não carrega bibliotecas de IA.
    return run_worker(getattr(importlib.import_module(module), name))


if __name__ == "__main__":
    sys.exit(main())
