import re
import unittest

from app import create_app
from models import ConnectivityEvent, Device, MonitoringCheck, db


class TestConfig:
    TESTING = True
    SECRET_KEY = "test-secret"
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SQLALCHEMY_TRACK_MODIFICATIONS = False


class DeviceManagementTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app(TestConfig)
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()
            db.engine.dispose()

    def post_with_csrf(self, url, data=None):
        page = self.client.get("/devices/new")
        token = re.search(
            rb'name="_csrf_token" value="([^"]+)"', page.data
        ).group(1).decode("ascii")
        form_data = dict(data or {})
        form_data["_csrf_token"] = token
        return self.client.post(url, data=form_data, follow_redirects=True)

    def test_registers_ipv4_and_ipv6_and_shows_devices(self):
        ipv4 = self.post_with_csrf("/devices/new", {
            "device_name": "Router",
            "ip_address": "192.0.2.1",
            "description": "Lab router",
        })
        ipv6 = self.post_with_csrf("/devices/new", {
            "device_name": "Switch",
            "ip_address": "2001:0db8:0:0:0:0:0:1",
        })

        self.assertIn(b"Router", ipv4.data)
        self.assertIn(b"Switch", ipv6.data)
        with self.app.app_context():
            self.assertEqual(Device.query.count(), 2)
            self.assertTrue(
                Device.query.filter_by(ip_address="2001:db8::1").first()
            )
        self.assertIn(b"Router", self.client.get("/").data)
        self.assertIn(b"Switch", self.client.get("/devices").data)

    def test_rejects_invalid_and_duplicate_normalized_addresses(self):
        self.post_with_csrf("/devices/new", {
            "device_name": "First",
            "ip_address": "2001:db8::1",
        })
        invalid = self.post_with_csrf("/devices/new", {
            "device_name": "Invalid",
            "ip_address": "999.1.1.1",
        })
        duplicate = self.post_with_csrf("/devices/new", {
            "device_name": "Duplicate",
            "ip_address": "2001:0db8:0:0:0:0:0:1",
        })

        self.assertIn(b"Enter a valid IPv4 or IPv6 address.", invalid.data)
        self.assertIn(b"That IP address is already registered.", duplicate.data)
        with self.app.app_context():
            self.assertEqual(Device.query.count(), 1)

    def test_edit_toggle_and_delete_cascade(self):
        self.post_with_csrf("/devices/new", {
            "device_name": "Router",
            "ip_address": "192.0.2.1",
        })
        with self.app.app_context():
            device = Device.query.one()
            device_id = device.id
            db.session.add(MonitoringCheck(device_id=device_id, status="online"))
            db.session.add(ConnectivityEvent(
                device_id=device_id,
                previous_status="unknown",
                new_status="online",
            ))
            db.session.commit()

        edited = self.post_with_csrf(f"/devices/{device_id}/edit", {
            "device_name": "Updated Router",
            "ip_address": "2001:db8::2",
        })
        self.assertIn(b"Updated Router", edited.data)

        self.post_with_csrf(f"/devices/{device_id}/toggle")
        with self.app.app_context():
            self.assertFalse(db.session.get(Device, device_id).is_active)

        deleted = self.post_with_csrf(f"/devices/{device_id}/delete")
        self.assertIn(b"monitoring history were deleted", deleted.data)
        with self.app.app_context():
            self.assertIsNone(db.session.get(Device, device_id))
            self.assertEqual(MonitoringCheck.query.count(), 0)
            self.assertEqual(ConnectivityEvent.query.count(), 0)

    def test_rejects_posts_without_valid_csrf_token(self):
        self.client.get("/devices/new")
        missing = self.client.post("/devices/new", data={
            "device_name": "Router",
            "ip_address": "192.0.2.1",
        })
        unicode_token = self.client.post("/devices/new", data={
            "device_name": "Router",
            "ip_address": "192.0.2.1",
            "_csrf_token": "é",
        })

        self.assertEqual(missing.status_code, 400)
        self.assertEqual(unicode_token.status_code, 400)
        with self.app.app_context():
            self.assertEqual(Device.query.count(), 0)


if __name__ == "__main__":
    unittest.main()
