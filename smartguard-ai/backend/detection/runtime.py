"""Execução dos modelos. O resto do sistema não sabe qual biblioteca nem qual processador está por baixo."""

import importlib.util
import logging
import threading
from pathlib import Path
from typing import Any, Literal, Protocol

import numpy as np

from backend.detection.policy import Device

logger = logging.getLogger(__name__)


class Runtime(Protocol):
    # Nome para o painel: "Processador", "Placa NVIDIA"...
    device: Literal["cpu", "intel", "nvidia"]
    library: str

    def prepare(self, height: int, width: int) -> None:
        """Deixa pronto para imagens deste tamanho. Demora alguns segundos na primeira vez."""

    def run(self, images: np.ndarray) -> np.ndarray:
        """Recebe imagens (n, 3, altura, largura) entre 0 e 1. Pode ser chamado por várias linhas de execução."""


class OpenVinoRuntime:
    library = "OpenVINO"

    def __init__(self, path: Path, workers: int, target: Literal["CPU", "GPU"] = "CPU") -> None:
        import openvino

        core = openvino.Core()
        self._core = core
        self._model = core.read_model(path)
        self._target = target
        self.device: Literal["cpu", "intel", "nvidia"] = "cpu" if target == "CPU" else "intel"
        # Uma linha de cálculo por análise simultânea: rende mais do que dividir cada análise em várias.
        self._config: dict[str, Any] = (
            {
                "PERFORMANCE_HINT": "THROUGHPUT",
                "NUM_STREAMS": workers,
                "INFERENCE_NUM_THREADS": workers,
                "ENABLE_CPU_PINNING": False,
            }
            if target == "CPU"
            else {"PERFORMANCE_HINT": "LATENCY"}
        )
        self._compiled: dict[tuple[int, int], Any] = {}
        self._lock = threading.Lock()
        self._local = threading.local()

    def prepare(self, height: int, width: int) -> None:
        self._compile(height, width)

    def _compile(self, height: int, width: int) -> Any:
        with self._lock:
            compiled = self._compiled.get((height, width))
            if compiled is None:
                model = self._model.clone()
                model.reshape([1, 3, height, width])
                compiled = self._core.compile_model(model, self._target, self._config)
                self._compiled[height, width] = compiled
            return compiled

    def run(self, images: np.ndarray) -> np.ndarray:
        height, width = images.shape[2:]
        requests = self._local.__dict__.setdefault("requests", {})
        request = requests.get((height, width))
        if request is None:
            request = requests[height, width] = self._compile(height, width).create_infer_request()
        request.infer([images], share_inputs=True)
        return request.get_output_tensor(0).data.copy()


class OnnxRuntime:
    library = "ONNX Runtime"

    def __init__(self, path: Path, workers: int, target: Literal["cpu", "nvidia"] = "cpu") -> None:
        import onnxruntime

        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        options.log_severity_level = 3
        # Sem isto, as linhas de execução ficam girando à espera de trabalho e gastam processador à toa.
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        providers: list[Any] = ["CPUExecutionProvider"]
        if target == "nvidia":
            if hasattr(onnxruntime, "preload_dlls"):
                onnxruntime.preload_dlls()
            providers = [("CUDAExecutionProvider", {"cudnn_conv_algo_search": "HEURISTIC"}), *providers]
        self._session = onnxruntime.InferenceSession(str(path), options, providers=providers)
        used = self._session.get_providers()[0]
        if target == "nvidia" and used != "CUDAExecutionProvider":
            raise RuntimeError("A placa NVIDIA não respondeu")
        self.device: Literal["cpu", "intel", "nvidia"] = target
        self._input = self._session.get_inputs()[0].name

    def prepare(self, height: int, width: int) -> None:
        self.run(np.zeros((1, 3, height, width), np.float32))

    def run(self, images: np.ndarray) -> np.ndarray:
        return self._session.run(None, {self._input: images})[0]


def _has(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


def _candidates(device: Device) -> list[str]:
    """Ordem de tentativa. No automático, uma placa disponível vem antes do processador."""
    order: list[str] = []
    if device in ("auto", "nvidia") and _has("onnxruntime"):
        import onnxruntime

        if "CUDAExecutionProvider" in onnxruntime.get_available_providers():
            order.append("nvidia")
    if device in ("auto", "intel") and _has("openvino"):
        import openvino

        if any(name.startswith("GPU") for name in openvino.Core().available_devices):
            order.append("intel")
    if _has("openvino"):
        order.append("openvino")
    if _has("onnxruntime"):
        order.append("onnxruntime")
    return order


def open_runtime(path: Path, workers: int, device: Device = "auto") -> tuple[Runtime, str | None]:
    """Abre o modelo no melhor equipamento disponível.

    Devolve também um aviso quando o equipamento pedido não pôde ser usado: a análise continua no
    processador, e o painel conta o que aconteceu.
    """
    problems: list[str] = []
    for name in _candidates(device):
        try:
            runtime: Runtime
            match name:
                case "nvidia":
                    runtime = OnnxRuntime(path, workers, "nvidia")
                case "intel":
                    runtime = OpenVinoRuntime(path, workers, "GPU")
                case "openvino":
                    runtime = OpenVinoRuntime(path, workers)
                case _:
                    runtime = OnnxRuntime(path, workers)
        except Exception as exc:
            # Cada biblioteca tem os próprios tipos de erro, e qualquer um deles significa "tente a próxima".
            logger.warning("Não foi possível analisar com %s: %s", name, exc)
            problems.append(name)
            continue
        warning = None
        if device not in ("auto", runtime.device):
            chosen = {"nvidia": "placa NVIDIA", "intel": "placa Intel"}.get(device, "opção escolhida")
            warning = f"A {chosen} não está disponível. A análise segue no processador."
        return runtime, warning
    raise RuntimeError("Nenhuma biblioteca de IA disponível" + (f" ({', '.join(problems)})" if problems else ""))
