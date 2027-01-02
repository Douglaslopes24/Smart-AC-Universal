import json
import logging
import os
import subprocess
import sys
import uuid

import pytest
from pydantic import ValidationError

from backend.core.ids import uuid7
from backend.core.logging import JsonFormatter, redact
from backend.system.metrics import parse_nvidia_smi


@pytest.mark.parametrize(
    ("raw", "leak"),
    [
        ("rtsp://admin:s3nh@F0rte@192.168.0.9:554/ch1", "F0rte"),
        ("rtsp://:segredo@10.0.0.2/live", "segredo"),
        ("rtsp://10.0.0.5:554/user=admin_password=ab_cd_channel=1_stream=0.sdp", "ab_cd"),
        ("http://10.0.0.5/snap.jpg?user=admin&password=ab_cd&x=1", "ab_cd"),
        ("POST https://api.telegram.org/bot123456789:AAExemploDeTokenDoTelegram123456/sendPhoto", "AAExemplo"),
        ("Authorization: Bearer EAAGexemplodetokendowhatsapp", "EAAGexemplo"),
        ('{"password": "ab cd", "host": "x"}', "ab cd"),
    ],
)
def test_logs_never_show_secrets(raw, leak):
    cleaned = redact(raw)
    assert leak not in cleaned
    assert "***" in cleaned


@pytest.mark.parametrize(
    "raw", ["rtsp://192.168.0.9:554/ch1", "http://go2rtc:1984/api/streams", "Câmera portão: 10:22"]
)
def test_logs_keep_normal_text(raw):
    assert redact(raw) == raw


def test_json_log_hides_sensitive_context():
    record = logging.makeLogRecord(
        {
            "msg": "teste %s",
            "args": ("ok",),
            "levelname": "INFO",
            "name": "x",
            "camera_password": "abc",
            "camera": "portão",
        }
    )
    data = json.loads(JsonFormatter("api").format(record))
    assert data["message"] == "teste ok"
    assert data["context"] == {"camera_password": "***", "camera": "portão"}


def test_uuid7_is_ordered_and_valid():
    ids = [uuid7() for _ in range(5000)]
    assert ids == sorted(ids)
    assert len(set(ids)) == len(ids)
    assert all(i.version == 7 and i.variant == uuid.RFC_4122 for i in ids)


@pytest.mark.parametrize("key", ["curta", "troque-esta-chave-por-uma-aleatoria-1234", "a" * 64])
def test_weak_master_key_is_refused(key):
    from backend.core.config import Settings

    with pytest.raises(ValidationError):
        Settings(database_url="postgresql://x/y", secret_key=key)


def test_secret_round_trip_and_key_change(settings, monkeypatch):
    from backend.core import crypto

    token = crypto.encrypt("senha da câmera")
    assert "senha" not in token
    assert crypto.decrypt(token) == "senha da câmera"
    with pytest.raises(crypto.SecretUnreadableError):
        crypto.decrypt(token, purpose="outra")


def test_nvidia_smi_parsing():
    output = "0, NVIDIA GeForce RTX 3060, 37, 4, 12, 2048, 12288, 61\n1, NVIDIA T400, [N/A], 0, 0, 100, 2048, 40\n"
    first, second = parse_nvidia_smi(output)
    assert first["name"] == "NVIDIA GeForce RTX 3060"
    assert first["percent"] == 37
    assert first["memory_total"] == 12288 * 1024**2
    assert second["percent"] is None


def test_the_panel_knows_every_setting_and_carries_no_model_library():
    """Cada módulo registra os próprios ajustes ao ser importado: o servidor do painel precisa conhecer todos.

    Ele roda sem as bibliotecas de IA. A conferência é em um processo limpo, porque os outros testes as carregam.
    """
    code = """
import json, sys
import backend.api.app, backend.behavior.worker, backend.integrations.worker
from backend.cameras.options import OPTIONS
from backend.system.settings import SECTIONS
heavy = {"numpy", "cv2", "openvino", "onnxruntime", "lap"} & {name.partition(".")[0] for name in sys.modules}
print(json.dumps([sorted(SECTIONS), sorted(OPTIONS), sorted(heavy)]))
"""
    environment = {
        **os.environ, "SMARTGUARD_ENVIRONMENT": "test", "SMARTGUARD_SECRET_KEY": "0123456789abcdef" * 4,
        "SMARTGUARD_DATABASE_URL": "postgresql://x:x@127.0.0.1/x", "SMARTGUARD_REDIS_URL": "redis://127.0.0.1",
    }  # fmt: skip
    answer = subprocess.run(
        [sys.executable, "-c", code], env=environment, capture_output=True, text=True, check=True
    )
    sections, options, heavy = json.loads(answer.stdout)
    assert sections == ["alerts", "behavior", "detection", "environment", "general", "recording", "risk"]
    assert options == ["behavior", "detection", "environment", "recording", "risk"]
    assert heavy == []
