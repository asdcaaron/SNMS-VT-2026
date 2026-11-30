import csv
import io
import unittest

from app import create_app
from models import Device, MonitoringCheck, db, utc_now


class TestConfig:
    TESTING = True
    SECRET_KEY = "test-secret"
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SQLALCHEMY_TRACK_MODIFICATIONS = False


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app(TestConfig)
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()
            db.engine.dispose()

    def test_history_and_report_summaries_use_recorded_checks(self):
        with self.app.app_context():
            monitored = Device(
                device_name="=HYPERLINK",
                ip_address="192.0.2.30",
            )
            empty = Device(
                device_name="No History",
                ip_address="192.0.2.31",
            )
            db.session.add_all([monitored, empty])
            db.session.flush()
            db.session.add_all([
                MonitoringCheck(
                    device_id=monitored.id,
                    status="online",
                    response_time_ms=4,
                    checked_at=utc_now(),
                ),
                MonitoringCheck(
                    device_id=monitored.id,
                    status="online",
                    response_time_ms=6,
                    checked_at=utc_now(),
                ),
                MonitoringCheck(
                    device_id=monitored.id,
                    status="no_response",
                    error_message="=2+2",
                    checked_at=utc_now(),
                ),
            ])
            db.session.commit()
            monitored_id = monitored.id

        history = self.client.get(f"/devices/{monitored_id}/history")
        self.assertEqual(history.status_code, 200)
        self.assertIn(b"66.67%", history.data)
        self.assertIn(b"5.00 ms", history.data)
        self.assertIn(b"Monitoring Records", history.data)

        report = self.client.get("/reports")
        self.assertEqual(report.status_code, 200)
        self.assertIn(b"66.67%", report.data)
        self.assertIn(b"No History", report.data)
        self.assertIn(b"--", report.data)
        self.assertIn(b"/reports/export.csv", report.data)

    def test_csv_export_downloads_records_and_escapes_formula_cells(self):
        with self.app.app_context():
            device = Device(
                device_name="=HYPERLINK",
                ip_address="192.0.2.40",
            )
            db.session.add(device)
            db.session.flush()
            db.session.add(MonitoringCheck(
                device_id=device.id,
                status="no_response",
                checked_at=utc_now(),
                error_message="=2+2",
            ))
            db.session.commit()

        response = self.client.get("/reports/export.csv")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "text/csv")
        self.assertIn(
            "attachment; filename=snms-monitoring-report.csv",
            response.headers["Content-Disposition"],
        )
        rows = list(csv.reader(io.StringIO(
            response.get_data(as_text=True).lstrip("\ufeff")
        )))
        self.assertEqual(rows[0], [
            "check_id",
            "device_name",
            "ip_address",
            "status",
            "response_time_ms",
            "checked_at",
            "error_message",
        ])
        self.assertEqual(rows[1][1], "'=HYPERLINK")
        self.assertEqual(rows[1][6], "'=2+2")


if __name__ == "__main__":
    unittest.main()
