import threading
import subprocess
import unittest
from unittest.mock import patch

from app import create_app
from models import ConnectivityEvent, Device, MonitoringCheck, db
from monitor import ping_device, run_monitor_cycle, start_monitoring_worker


class TestConfig:
    TESTING = True
    SECRET_KEY = "test-secret"
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    PING_TIMEOUT_SECONDS = 1


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app(TestConfig)

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()
            db.engine.dispose()

    def test_ping_uses_one_validated_ip_without_shell(self):
        result = subprocess.CompletedProcess(
            args=["ping"], returncode=0, stdout="", stderr=""
        )
        with patch("monitor.platform.system", return_value="Windows"):
            with patch("monitor.subprocess.run", return_value=result) as run:
                status, response_time, error = ping_device("2001:0db8::1", 1)

        self.assertEqual(status, "online")
        self.assertIsNotNone(response_time)
        self.assertIsNone(error)
        args, kwargs = run.call_args
        self.assertEqual(args[0][-1], "2001:db8::1")
        self.assertEqual(args[0][1:3], ["-n", "1"])
        self.assertNotIn("shell", kwargs)

    def test_invalid_ip_is_not_passed_to_ping(self):
        with patch("monitor.subprocess.run") as run:
            result = ping_device("192.0.2.1; unexpected", 1)

        self.assertEqual(result, ("no_response", None, "Invalid IP address."))
        run.assert_not_called()

    def test_cycle_checks_active_devices_and_records_transitions_only(self):
        with self.app.app_context():
            active = Device(device_name="Active", ip_address="192.0.2.10")
            inactive = Device(
                device_name="Inactive",
                ip_address="192.0.2.11",
                is_active=False,
            )
            db.session.add_all([active, inactive])
            db.session.commit()

        with patch(
            "monitor.ping_device",
            return_value=("online", 4.25, None),
        ) as ping:
            run_monitor_cycle(self.app)
            run_monitor_cycle(self.app)

        self.assertEqual(ping.call_count, 2)
        with self.app.app_context():
            active = Device.query.filter_by(device_name="Active").one()
            inactive = Device.query.filter_by(device_name="Inactive").one()
            self.assertEqual(active.last_status, "online")
            self.assertIsNotNone(active.last_checked)
            self.assertEqual(inactive.last_status, "unknown")
            checks = MonitoringCheck.query.all()
            self.assertEqual(len(checks), 2)
            self.assertTrue(all(check.response_time_ms == 4.25 for check in checks))
            events = ConnectivityEvent.query.all()
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].previous_status, "unknown")
            self.assertEqual(events[0].new_status, "online")

    def test_no_response_is_saved_as_observation_and_transition(self):
        with self.app.app_context():
            device = Device(device_name="Test", ip_address="192.0.2.20")
            db.session.add(device)
            db.session.commit()

        with patch(
            "monitor.ping_device",
            return_value=("no_response", None, "No ICMP response received."),
        ):
            run_monitor_cycle(self.app)

        with self.app.app_context():
            check = MonitoringCheck.query.one()
            event = ConnectivityEvent.query.one()
            self.assertEqual(check.status, "no_response")
            self.assertIsNone(check.response_time_ms)
            self.assertEqual(check.error_message, "No ICMP response received.")
            self.assertEqual(event.new_status, "no_response")

    def test_worker_runs_immediately_and_stops_when_signaled(self):
        cycle_completed = threading.Event()

        with patch(
            "monitor.run_monitor_cycle",
            side_effect=lambda app: cycle_completed.set(),
        ):
            thread, stop_event = start_monitoring_worker(self.app)
            self.assertTrue(cycle_completed.wait(timeout=1))
            stop_event.set()
            thread.join(timeout=1)

        self.assertFalse(thread.is_alive())


if __name__ == "__main__":
    unittest.main()
