"""ICMP monitoring service and background worker."""

import ipaddress
import logging
import platform
import subprocess
import threading
import time

from sqlalchemy.exc import SQLAlchemyError

from models import ConnectivityEvent, Device, MonitoringCheck, db, utc_now


logger = logging.getLogger(__name__)


def ping_device(ip_address, timeout_seconds=2):
    """Ping one IP address and return its observation and elapsed time."""
    try:
        normalized_ip = str(ipaddress.ip_address(ip_address))
    except ValueError:
        return "no_response", None, "Invalid IP address."

    timeout_seconds = float(timeout_seconds)
    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be greater than zero")

    if platform.system().lower() == "windows":
        command = [
            "ping",
            "-n", "1",
            "-w", str(max(1, int(timeout_seconds * 1000))),
            normalized_ip,
        ]
    else:
        command = [
            "ping",
            "-c", "1",
            "-W", str(max(1, int(timeout_seconds))),
            normalized_ip,
        ]

    start_time = time.perf_counter()
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout_seconds + 2,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return "no_response", None, "Ping command timed out."
    except OSError as error:
        logger.exception("Could not run ping for %s", normalized_ip)
        return "no_response", None, str(error)[:500]

    if result.returncode == 0:
        elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
        return "online", elapsed_ms, None

    message = (
        result.stderr.strip()
        or result.stdout.strip()
        or "No ICMP response received."
    )
    return "no_response", None, message[:500]


def run_monitor_cycle(app):
    """Check each active registered device once and persist its result."""
    with app.app_context():
        devices = Device.query.filter_by(is_active=True).all()

        for device in devices:
            device_name = device.device_name
            ip_address = device.ip_address
            previous_status = device.last_status
            status, response_time, error_message = ping_device(
                ip_address,
                app.config.get("PING_TIMEOUT_SECONDS", 2),
            )
            checked_at = utc_now()

            db.session.add(MonitoringCheck(
                device_id=device.id,
                status=status,
                response_time_ms=response_time,
                checked_at=checked_at,
                error_message=error_message,
            ))
            device.last_status = status
            device.last_checked = checked_at

            if previous_status != status:
                db.session.add(ConnectivityEvent(
                    device_id=device.id,
                    previous_status=previous_status,
                    new_status=status,
                    event_time=checked_at,
                    description=(
                        f"ICMP monitoring changed status from "
                        f"{previous_status} to {status}."
                    ),
                ))

            try:
                db.session.commit()
                logger.info(
                    "Checked %s (%s): %s",
                    device_name,
                    ip_address,
                    status,
                )
            except SQLAlchemyError:
                db.session.rollback()
                logger.exception(
                    "Could not save monitoring result for %s",
                    ip_address,
                )


def start_monitoring_worker(app):
    """Start a daemon worker that repeats monitoring cycles."""
    stop_event = threading.Event()
    interval = max(5, int(app.config.get("MONITOR_INTERVAL_SECONDS", 60)))

    def worker():
        logger.info("Monitoring worker started. Interval: %s seconds.", interval)
        while not stop_event.is_set():
            try:
                run_monitor_cycle(app)
            except Exception:
                logger.exception("Monitoring cycle failed.")
            stop_event.wait(interval)

    thread = threading.Thread(
        target=worker,
        name="snms-monitor-worker",
        daemon=True,
    )
    thread.start()
    return thread, stop_event
