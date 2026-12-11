"""load_settings() birim testleri - C4: mqtt.broker_host/broker_port/qos
için env var override + doğrulama (önceden sadece username/password kapsanıyordu)."""

import pytest

from park_slot.settings import load_settings


def _write_yaml(tmp_path, content: str):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(content, encoding="utf-8")
    return config_path


def test_mqtt_broker_host_and_port_resolve_from_env(tmp_path, monkeypatch):
    monkeypatch.setenv("MQTT_HOST", "mosquitto.internal")
    monkeypatch.setenv("MQTT_PORT", "8883")
    config_path = _write_yaml(
        tmp_path,
        """
mqtt:
  broker_host: "${MQTT_HOST}"
  broker_port: "${MQTT_PORT}"
""",
    )

    settings = load_settings(config_path)

    assert settings.mqtt.broker_host == "mosquitto.internal"
    assert settings.mqtt.broker_port == 8883
    assert isinstance(settings.mqtt.broker_port, int)


def test_missing_env_var_raises(tmp_path, monkeypatch):
    monkeypatch.delenv("MQTT_HOST", raising=False)
    config_path = _write_yaml(tmp_path, 'mqtt:\n  broker_host: "${MQTT_HOST}"\n')

    with pytest.raises(RuntimeError):
        load_settings(config_path)


def test_non_integer_port_env_value_raises_clear_error(tmp_path, monkeypatch):
    monkeypatch.setenv("MQTT_PORT", "not-a-number")
    config_path = _write_yaml(tmp_path, 'mqtt:\n  broker_port: "${MQTT_PORT}"\n')

    with pytest.raises(RuntimeError, match="bir tam sayı değil"):
        load_settings(config_path)


def test_qos_zero_is_rejected(tmp_path):
    config_path = _write_yaml(tmp_path, "mqtt:\n  qos: 0\n")

    with pytest.raises(RuntimeError, match="QoS>=1"):
        load_settings(config_path)


def test_qos_one_is_accepted(tmp_path):
    config_path = _write_yaml(tmp_path, "mqtt:\n  qos: 1\n")

    settings = load_settings(config_path)

    assert settings.mqtt.qos == 1


def test_broker_port_out_of_range_is_rejected(tmp_path):
    config_path = _write_yaml(tmp_path, "mqtt:\n  broker_port: 99999\n")

    with pytest.raises(RuntimeError, match="geçerli bir port aralığında değil"):
        load_settings(config_path)
