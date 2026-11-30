import unittest

from app import create_app
from models import Device, MonitoringCheck, db, utc_now


class TestConfig:
    TESTING = True
    SECRET_KEY = "test-secret"
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SQLALCHEMY_TRACK_MODIFICATIONS = False


class DashboardApiTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app(TestConfig)
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()
            db.engine.dispose()

    def test_api_returns_status_summary_and_recent_successful_checks(self):
        with self.app.app_context():
            online = Device(
                device_name="Online Router",
                ip_address="192.0.2.50",
                last_status="online",
            )
            no_response = Device(
                device_name="No Response Router",
                ip_address="192.0.2.51",
                last_status="no_response",
                is_active=False,
            )
            unknown = Device(
                device_name="Unknown Router",
                ip_address="192.0.2.52",
            )
            db.session.add_all([online, no_response, unknown])
            db.session.flush()
            db.session.add_all([
                MonitoringCheck(
                    device_id=online.id,
                    status="online",
                    response_time_ms=12.5,
                    checked_at=utc_now(),
                ),
                MonitoringCheck(
                    device_id=no_response.id,
                    status="no_response",
                    checked_at=utc_now(),
                ),
            ])
            db.session.commit()

        response = self.client.get("/api/monitoring-data")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        data = response.get_json()

        self.assertEqual(data["status_distribution"], {
            "online": 1,
            "no_response": 1,
            "unknown": 1,
        })
        self.assertEqual(data["summary"], {
            "total_devices": 3,
            "active_devices": 2,
            "online_devices": 1,
            "average_response": 12.5,
        })
        self.assertEqual(data["response_chart"]["response_times"], [12.5])
        self.assertEqual(data["response_chart"]["devices"], ["Online Router"])
        self.assertEqual(len(data["response_chart"]["labels"]), 1)

    def test_api_returns_empty_chart_arrays_without_monitoring_records(self):
        response = self.client.get("/api/monitoring-data")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()

        self.assertEqual(data["status_distribution"], {
            "online": 0,
            "no_response": 0,
            "unknown": 0,
        })
        self.assertEqual(data["response_chart"]["labels"], [])
        self.assertEqual(data["response_chart"]["response_times"], [])
        self.assertEqual(data["response_chart"]["devices"], [])
        self.assertIsNone(data["summary"]["average_response"])

    def test_dashboard_renders_chart_containers_and_assets(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'id="deviceStatusChart"', response.data)
        self.assertIn(b'id="responseTimeChart"', response.data)
        self.assertIn(b"chart.umd.min.js", response.data)
        self.assertIn(b"dashboard-charts.js", response.data)


if __name__ == "__main__":
    unittest.main()
