import json
import logging
import math
import sys
from pathlib import Path

import pytest
from conftest import make_config

import truenas_exporter as exporter_module

REALTIME_FIXTURE = Path(__file__).parent / "fixtures" / "realtime" / "reporting_realtime_25_10_shape.json"


def _scalar_sample(families, name):
    family = next(family for family in families if family.name == name)
    assert family.samples
    return family.samples[0].value


def _event_snapshot_families(exporter):
    exporter._publish_cached_events_to_default_registry()
    exporter._publish_metric_snapshot()
    return list(exporter_module.TrueNASCollector(exporter).collect())


def test_collector_realtime_usage_only_omits_split_metrics():
    exporter = exporter_module.TrueNASExporter(make_config())

    exporter._dispatch_event("reporting.realtime", {"cpu": {"cpu": {"usage": 50.0}}})

    assert exporter._collector_event_scalars[exporter_module.CPU_USAGE_PERCENT._name] == 50.0
    assert exporter_module.CPU_USER_PERCENT._name not in exporter._collector_event_scalars
    assert exporter_module.CPU_IDLE_PERCENT._name not in exporter._collector_event_scalars


def test_collector_realtime_honors_explicit_cpu_split_values():
    exporter = exporter_module.TrueNASExporter(make_config())

    exporter._dispatch_event(
        "reporting.realtime",
        {"cpu": {"cpu": {"usage": 50.0, "user": 12.5, "idle": 81.25}}},
    )

    assert exporter._collector_event_scalars[exporter_module.CPU_USAGE_PERCENT._name] == 50.0
    assert exporter._collector_event_scalars[exporter_module.CPU_USER_PERCENT._name] == 12.5
    assert exporter._collector_event_scalars[exporter_module.CPU_IDLE_PERCENT._name] == 81.25


def test_collector_realtime_fixture_outputs_usage_without_fabricated_split():
    exporter = exporter_module.TrueNASExporter(make_config())
    payload = json.loads(REALTIME_FIXTURE.read_text(encoding="utf-8"))

    exporter._dispatch_event("reporting.realtime", payload)
    exporter._publish_cached_events_to_default_registry()
    exporter._publish_metric_snapshot()
    families = list(exporter_module.TrueNASCollector(exporter).collect())

    assert _scalar_sample(families, "truenas_cpu_usage_percent") == 25.0
    assert math.isnan(_scalar_sample(families, "truenas_cpu_user_percent"))
    assert math.isnan(_scalar_sample(families, "truenas_cpu_idle_percent"))


def test_legacy_app_and_vm_zero_values_are_exported():
    exporter = exporter_module.TrueNASExporter(make_config(exporter_mode="legacy"))

    exporter._dispatch_event("app.stats", {"fields": [{"app_name": "demo", "cpu_usage": 0.0}]})
    exporter._dispatch_event("virt.instance.metrics", {"fields": [{"name": "vm", "cpu": 0.0, "memory": 0.0}]})

    assert exporter_module.APP_CPU_PERCENT.labels(app="demo")._value.get() == 0.0
    assert exporter_module.VIRT_INSTANCE_CPU.labels(name="vm")._value.get() == 0.0
    assert exporter_module.VIRT_INSTANCE_MEM.labels(name="vm")._value.get() == 0.0


def test_collector_omits_expired_event_metrics(monkeypatch):
    now = {"value": 100.0}
    monkeypatch.setattr(exporter_module.time, "monotonic", lambda: now["value"])
    exporter = exporter_module.TrueNASExporter(make_config(event_stale_after_seconds=15))
    exporter._dispatch_event("reporting.realtime", {"cpu": {"cpu": {"usage": 25.0}}})

    families = _event_snapshot_families(exporter)
    assert _scalar_sample(families, exporter_module.CPU_USAGE_PERCENT._name) == 25.0

    now["value"] = 116.0
    families = _event_snapshot_families(exporter)
    assert math.isnan(_scalar_sample(families, exporter_module.CPU_USAGE_PERCENT._name))


def test_readiness_requires_recent_success(monkeypatch):
    now = {"value": 100.0}
    monkeypatch.setattr(exporter_module.time, "monotonic", lambda: now["value"])
    exporter = exporter_module.TrueNASExporter(make_config())
    assert exporter.is_ready() is False

    exporter._last_scrape_success_monotonic = 100.0
    assert exporter.is_ready() is True
    now["value"] = 200.0
    assert exporter.is_ready() is False


def test_load_config_supports_api_key_file(monkeypatch, tmp_path):
    key_file = tmp_path / "api-key"
    key_file.write_text("secret-from-file\n", encoding="utf-8")
    monkeypatch.setenv("TRUENAS_WS_URL", "wss://nas.example/api/current")
    monkeypatch.delenv("TRUENAS_API_KEY", raising=False)
    monkeypatch.setenv("TRUENAS_API_KEY_FILE", str(key_file))

    config = exporter_module._load_config()

    assert config.api_key == "secret-from-file"


def test_load_config_supports_custom_ca_file(monkeypatch, tmp_path):
    ca_file = tmp_path / "ca.pem"
    ca_file.write_text("test-ca", encoding="utf-8")
    monkeypatch.setenv("TRUENAS_WS_URL", "wss://nas.example/api/current")
    monkeypatch.setenv("TRUENAS_API_KEY", "secret")
    monkeypatch.setenv("TRUENAS_CA_FILE", str(ca_file))

    assert exporter_module._load_config().ca_file == str(ca_file)


def test_load_config_supports_bind_address(monkeypatch):
    monkeypatch.setenv("TRUENAS_WS_URL", "wss://nas.example/api/current")
    monkeypatch.setenv("TRUENAS_API_KEY", "secret")
    monkeypatch.setenv("EXPORTER_BIND_ADDRESS", "127.0.0.1")

    assert exporter_module._load_config().exporter_bind_address == "127.0.0.1"


def test_load_config_bind_address_defaults_to_all_interfaces(monkeypatch):
    monkeypatch.setenv("TRUENAS_WS_URL", "wss://nas.example/api/current")
    monkeypatch.setenv("TRUENAS_API_KEY", "secret")
    monkeypatch.delenv("EXPORTER_BIND_ADDRESS", raising=False)

    assert exporter_module._load_config().exporter_bind_address == ""


@pytest.mark.parametrize("value", ["127.0.0.1:9108", "nas example", " 127.0.0.1"])
def test_load_config_rejects_bind_address_with_port_or_spaces(monkeypatch, value):
    monkeypatch.setenv("TRUENAS_WS_URL", "wss://nas.example/api/current")
    monkeypatch.setenv("TRUENAS_API_KEY", "secret")
    monkeypatch.setenv("EXPORTER_BIND_ADDRESS", value)

    with pytest.raises(ValueError, match="EXPORTER_BIND_ADDRESS"):
        exporter_module._load_config()


@pytest.mark.parametrize("value", ["::1", "fd00::5", "2001:db8::1"])
def test_load_config_accepts_ipv6_bind_address(monkeypatch, value):
    """R05: bracket-free IPv6 literals contain ':' but must not be rejected as
    a host:port mistake — an operator on an IPv6-only management network needs
    to be able to restrict the bind address."""
    monkeypatch.setenv("TRUENAS_WS_URL", "wss://nas.example/api/current")
    monkeypatch.setenv("TRUENAS_API_KEY", "secret")
    monkeypatch.setenv("EXPORTER_BIND_ADDRESS", value)

    assert exporter_module._load_config().exporter_bind_address == value


def test_redacted_exception_log_preserves_traceback_without_host(caplog):
    runtime = sys.modules[exporter_module.TrueNASExporter.__module__]
    logger = logging.getLogger("truenas_exporter")
    caplog.set_level(logging.ERROR, logger="truenas_exporter")

    try:
        raise RuntimeError("connection failed: wss://nas.example:443/api/current")
    except RuntimeError:
        runtime._log_exception_redacted(
            logger,
            logging.ERROR,
            "scrubbed failure",
            "wss://nas.example/api/current",
        )

    assert "<redacted-host>" in caplog.text
    assert "Traceback (most recent call last)" in caplog.text
    assert "nas.example" not in caplog.text


def test_load_config_rejects_invalid_url_and_boolean(monkeypatch):
    monkeypatch.setenv("TRUENAS_WS_URL", "https://nas.example/api/current")
    monkeypatch.setenv("TRUENAS_API_KEY", "secret")
    with pytest.raises(ValueError, match="ws:// or wss://"):
        exporter_module._load_config()

    monkeypatch.setenv("TRUENAS_WS_URL", "wss://nas.example/api/current")
    monkeypatch.setenv("TRUENAS_VERIFY_TLS", "sometimes")
    with pytest.raises(ValueError, match="TRUENAS_VERIFY_TLS must be a boolean"):
        exporter_module._load_config()


def test_load_config_rejects_event_ttl_shorter_than_interval(monkeypatch):
    monkeypatch.setenv("TRUENAS_WS_URL", "wss://nas.example/api/current")
    monkeypatch.setenv("TRUENAS_API_KEY", "secret")
    monkeypatch.setenv("EVENT_INTERVAL_SECONDS", "30")
    monkeypatch.setenv("EVENT_STALE_AFTER_SECONDS", "15")
    with pytest.raises(ValueError, match="must be >= 2 \\* EVENT_INTERVAL_SECONDS"):
        exporter_module._load_config()


def test_load_config_rejects_event_ttl_below_twice_the_interval(monkeypatch):
    monkeypatch.setenv("TRUENAS_WS_URL", "wss://nas.example/api/current")
    monkeypatch.setenv("TRUENAS_API_KEY", "secret")
    monkeypatch.setenv("EVENT_INTERVAL_SECONDS", "10")
    # Exactly 2x is required; one second short must still be rejected so an event
    # arriving right at the expiry boundary can't flap present/absent.
    monkeypatch.setenv("EVENT_STALE_AFTER_SECONDS", "19")
    with pytest.raises(ValueError, match="must be >= 2 \\* EVENT_INTERVAL_SECONDS"):
        exporter_module._load_config()

    monkeypatch.setenv("EVENT_STALE_AFTER_SECONDS", "20")
    exporter_module._load_config()


@pytest.mark.parametrize(
    "event", ["core.get_jobs", "replication.query", "vm.query", "unknown.event"]
)
def test_load_config_rejects_sensitive_or_undocumented_events(monkeypatch, event):
    monkeypatch.setenv("TRUENAS_WS_URL", "wss://nas.example/api/current")
    monkeypatch.setenv("TRUENAS_API_KEY", "secret")
    monkeypatch.setenv("EVENT_SUBSCRIPTIONS", event)
    with pytest.raises(ValueError, match="sensitive/raw"):
        exporter_module._load_config()


def test_busy_event_path_expires_silent_subscription(monkeypatch):
    now = {"value": 100.0}
    monkeypatch.setattr(exporter_module.time, "monotonic", lambda: now["value"])
    exporter = exporter_module.TrueNASExporter(
        make_config(exporter_mode="legacy", event_subscriptions=["app.stats", "reporting.realtime"])
    )
    with exporter._lock:
        exporter._dispatch_event("app.stats", {"fields": [{"app_name": "demo", "cpu_usage": 1.0}]})
    now["value"] = 116.0
    with exporter._lock:
        exporter._expire_stale_events()
        exporter._dispatch_event("reporting.realtime", {"cpu": {"cpu": {"usage": 2.0}}})
    assert "app.stats" in exporter._expired_events

@pytest.mark.parametrize(
    ("environment", "message"),
    [
        ({"TRUENAS_API_KEY": "", "TRUENAS_API_KEY_FILE": "/missing/key"}, "cannot be read"),
        ({"TRUENAS_CA_FILE": "/missing/ca"}, "does not exist"),
        ({"FILESYSTEM_PATHS": "relative/path"}, "must be absolute"),
        ({"EXPORTER_MODE": "other"}, "must be either"),
    ],
)
def test_load_config_rejects_invalid_paths_and_mode(monkeypatch, environment, message):
    monkeypatch.setenv("TRUENAS_WS_URL", "wss://nas.example/api/current")
    monkeypatch.setenv("TRUENAS_API_KEY", "secret")
    for name, value in environment.items():
        monkeypatch.setenv(name, value)

    with pytest.raises(ValueError, match=message):
        exporter_module._load_config()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("EXPORTER_PORT", "0"),
        ("SCRAPE_INTERVAL_SECONDS", "-1"),
        ("SCRAPE_BUDGET_SECONDS", "invalid"),
        ("MAX_DATASETS", "0"),
    ],
)
def test_load_config_rejects_invalid_numeric_values(monkeypatch, name, value):
    monkeypatch.setenv("TRUENAS_WS_URL", "wss://nas.example/api/current")
    monkeypatch.setenv("TRUENAS_API_KEY", "secret")
    monkeypatch.setenv(name, value)

    with pytest.raises(ValueError, match=name):
        exporter_module._load_config()


def test_jsonrpc_client_enforces_total_deadline(monkeypatch):
    client = exporter_module.JsonRpcWsClient(
        "ws://nas.example/api/current",
        timeout_seconds=20,
        verify_tls=True,
        deadline_monotonic=10.0,
    )

    class FakeSocket:
        def send(self, _payload):
            return None

        def recv(self):
            raise AssertionError("recv must not run after the deadline")

    client._ws = FakeSocket()
    monkeypatch.setattr(exporter_module.time, "monotonic", lambda: 11.0)

    with pytest.raises(TimeoutError, match="budget exhausted"):
        client.call("system.info")


def test_counter_metric_families_use_prometheus_total_suffix(monkeypatch):
    exporter = exporter_module.TrueNASExporter(make_config())
    before_events = exporter_module.EVENT_MESSAGES_TOTAL.labels(
        event="reporting.realtime"
    )._value.get()
    exporter_module.API_CALL_ERRORS_TOTAL.labels(method="system.info", error_type="TimeoutError").inc(2)
    exporter_module.COLLECTOR_ERRORS_TOTAL.labels(collector="system").inc()
    exporter_module.EVENT_MESSAGES_TOTAL.labels(event="reporting.realtime").inc(3)
    exporter._publish_metric_snapshot()

    families = list(exporter_module.TrueNASCollector(exporter).collect())
    samples = {sample.name: sample.value for family in families for sample in family.samples}

    assert samples["truenas_api_call_errors_total"] == 2.0
    assert samples["truenas_collector_errors_total"] == 1.0
    assert samples["truenas_event_messages_total"] == before_events + 3.0
    assert all(
        not math.isnan(samples[name])
        for name in (
            "truenas_api_call_errors_total",
            "truenas_collector_errors_total",
            "truenas_event_messages_total",
        )
    )


class _PermissionDeniedClient:
    """Fake client: interface.* is denied with EACCES, everything else works."""

    def __init__(self, transport_module, denied=("interface.has_pending_changes",), errname="EACCES"):
        self.calls = []
        self._transport = transport_module
        self.denied = set(denied)
        self.errname = errname

    def call(self, method, params=None):
        self.calls.append(method)
        if method in self.denied:
            raise self._transport.JsonRpcError(
                f"{method} failed (code=-32001) [{self.errname}]", code=-32001, errname=self.errname,
            )
        return 0


def _permission_gauge(exporter_module):
    return {
        sample.labels["method"]: sample.value
        for family in exporter_module.EXPORTER_METHOD_PERMISSION_DENIED.collect()
        for sample in family.samples
    }


def test_permission_denied_method_backs_off_then_retries(monkeypatch):
    """Issue #1: a read-only key must not hammer EACCES methods every cycle."""
    runtime = sys.modules[exporter_module.TrueNASExporter.__module__]
    transport_module = sys.modules[runtime.JsonRpcWsClient.__module__]
    now = [1000.0]
    monkeypatch.setattr(runtime.time, "monotonic", lambda: now[0])
    exporter = runtime.TrueNASExporter(make_config(exporter_mode="legacy"))
    exporter_module.EXPORTER_METHOD_PERMISSION_DENIED.clear()
    errors_before = exporter_module.API_CALL_ERRORS_TOTAL.labels(
        method="interface.has_pending_changes", error_type="JsonRpcError"
    )._value.get()
    client = _PermissionDeniedClient(transport_module)

    exporter._collect_network_extras(client, {})
    assert client.calls.count("interface.has_pending_changes") == 1
    assert _permission_gauge(exporter_module) == {"interface.has_pending_changes": 1.0}

    # Poll gauges are cleared each cycle; the suppressed call re-sets the gauge
    # without sending an RPC or counting another API error.
    for _ in range(5):
        now[0] += 60
        exporter._reset_poll_metrics()
        exporter._collect_network_extras(client, {})
    assert client.calls.count("interface.has_pending_changes") == 1
    assert client.calls.count("interface.checkin_waiting") == 6
    assert _permission_gauge(exporter_module) == {"interface.has_pending_changes": 1.0}
    assert exporter_module.API_CALL_ERRORS_TOTAL.labels(
        method="interface.has_pending_changes", error_type="JsonRpcError"
    )._value.get() == errors_before + 1

    # After the backoff the method is probed again; a granted role recovers.
    now[0] += runtime.PERMISSION_DENIED_BACKOFF_SECONDS
    client.denied.clear()
    exporter._reset_poll_metrics()
    exporter._collect_network_extras(client, {})
    assert client.calls.count("interface.has_pending_changes") == 2
    assert _permission_gauge(exporter_module) == {}
    assert exporter_module.INTERFACE_HAS_PENDING_CHANGES._value.get() == 0


def test_non_permission_call_errors_do_not_back_off():
    runtime = sys.modules[exporter_module.TrueNASExporter.__module__]
    transport_module = sys.modules[runtime.JsonRpcWsClient.__module__]
    exporter = runtime.TrueNASExporter(make_config(exporter_mode="legacy"))
    exporter_module.EXPORTER_METHOD_PERMISSION_DENIED.clear()
    client = _PermissionDeniedClient(transport_module, errname="EINVAL")

    for _ in range(3):
        exporter._collect_network_extras(client, {})

    assert client.calls.count("interface.has_pending_changes") == 3
    assert _permission_gauge(exporter_module) == {}


def test_permission_backoff_clears_on_profile_change():
    runtime = sys.modules[exporter_module.TrueNASExporter.__module__]
    transport_module = sys.modules[runtime.JsonRpcWsClient.__module__]
    exporter = runtime.TrueNASExporter(make_config(exporter_mode="legacy"))
    client = _PermissionDeniedClient(transport_module)

    exporter._collect_network_extras(client, {})
    assert "interface.has_pending_changes" in exporter._permission_denied_until

    exporter._note_profile(runtime.get_profile("27.0"))
    assert exporter._permission_denied_until == {}
