"""Flask application entry point for SNMS-VT-2026."""

from pathlib import Path
import csv
import hmac
import ipaddress
import io
import secrets

from flask import (
    Flask, Response, abort, flash, jsonify, redirect, render_template, request,
    session, stream_with_context, url_for,
)
from sqlalchemy import case, func, text
from sqlalchemy.exc import IntegrityError

from models import ConnectivityEvent, Device, MonitoringCheck, db


def create_app(config_object="config.Config"):
    """Create the Flask app and initialize its local SQLite database."""
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_object)

    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    db.init_app(app)

    # Importing the model classes above registers their tables with SQLAlchemy.

    # Models will be imported here as they are added, so create_all can
    # discover them without creating a fabricated database or sample results.
    with app.app_context():
        db.create_all()

    def get_csrf_token():
        token = session.get("_csrf_token")
        if token is None:
            token = secrets.token_urlsafe(32)
            session["_csrf_token"] = token
        return token

    @app.context_processor
    def inject_csrf_token():
        return {"csrf_token": get_csrf_token}

    @app.before_request
    def protect_post_requests():
        if request.method == "POST":
            expected = session.get("_csrf_token", "")
            supplied = request.form.get("_csrf_token", "")
            if not expected or not hmac.compare_digest(
                expected.encode("utf-8"), supplied.encode("utf-8")
            ):
                abort(400, description="Invalid or missing CSRF token.")

    def validate_device_form(device=None):
        name = request.form.get("device_name", "").strip()
        raw_ip = request.form.get("ip_address", "").strip()
        description = request.form.get("description", "").strip()
        values = {
            "device_name": name,
            "ip_address": raw_ip,
            "description": description,
        }
        errors = []

        if not name:
            errors.append("Device name is required.")
        elif len(name) > 100:
            errors.append("Device name must be 100 characters or fewer.")

        normalized_ip = ""
        if not raw_ip:
            errors.append("An IP address is required.")
        else:
            try:
                normalized_ip = str(ipaddress.ip_address(raw_ip))
            except ValueError:
                errors.append("Enter a valid IPv4 or IPv6 address.")

        if normalized_ip:
            duplicate = Device.query.filter_by(ip_address=normalized_ip).first()
            if duplicate and (device is None or duplicate.id != device.id):
                errors.append("That IP address is already registered.")

        if len(description) > 255:
            errors.append("Description must be 255 characters or fewer.")

        return values, normalized_ip, errors

    @app.get("/")
    def dashboard():
        """Render the initial dashboard using actual database records."""
        stats = {
            "total_devices": Device.query.count(),
            "active_devices": Device.query.filter_by(is_active=True).count(),
            "online_devices": Device.query.filter_by(last_status="online").count(),
            "no_response_devices": Device.query.filter_by(last_status="no_response").count(),
            "unknown_devices": Device.query.filter_by(last_status="unknown").count(),
            "average_response_ms": db.session.query(
                func.avg(MonitoringCheck.response_time_ms)
            ).filter(
                MonitoringCheck.status == "online",
                MonitoringCheck.response_time_ms.is_not(None),
            ).scalar(),
        }
        recent_devices = Device.query.order_by(Device.device_name.asc()).limit(100).all()
        recent_events = ConnectivityEvent.query.order_by(
            ConnectivityEvent.event_time.desc()
        ).limit(10).all()
        return render_template(
            "dashboard.html", stats=stats, recent_devices=recent_devices,
            recent_events=recent_events
        )

    @app.get("/devices")
    def devices():
        all_devices = Device.query.order_by(Device.device_name.asc()).all()
        return render_template("devices.html", devices=all_devices)

    @app.route("/devices/new", methods=["GET", "POST"])
    def add_device():
        values = {"device_name": "", "ip_address": "", "description": ""}

        if request.method == "POST":
            values, ip_address, errors = validate_device_form()
            if errors:
                for error in errors:
                    flash(error, "error")
            else:
                device = Device(
                    device_name=values["device_name"],
                    ip_address=ip_address,
                    description=values["description"] or None,
                )
                db.session.add(device)
                try:
                    db.session.commit()
                    flash(f"{device.device_name} was registered successfully.", "success")
                    return redirect(url_for("devices"))
                except IntegrityError:
                    db.session.rollback()
                    flash("That IP address is already registered.", "error")

        return render_template(
            "device_form.html",
            page_title="Register Device",
            submit_label="Register Device",
            device=values,
        )

    @app.route("/devices/<int:device_id>/edit", methods=["GET", "POST"])
    def edit_device(device_id):
        device = db.get_or_404(Device, device_id)
        values = device

        if request.method == "POST":
            values, ip_address, errors = validate_device_form(device)
            if errors:
                for error in errors:
                    flash(error, "error")
            else:
                device.device_name = values["device_name"]
                device.ip_address = ip_address
                device.description = values["description"] or None
                try:
                    db.session.commit()
                    flash("Device details updated.", "success")
                    return redirect(url_for("devices"))
                except IntegrityError:
                    db.session.rollback()
                    flash("That IP address is already registered.", "error")

        return render_template(
            "device_form.html",
            page_title="Edit Device",
            submit_label="Save Changes",
            device=values,
        )

    @app.post("/devices/<int:device_id>/toggle")
    def toggle_device(device_id):
        device = db.get_or_404(Device, device_id)
        device.is_active = not device.is_active
        db.session.commit()
        state = "activated" if device.is_active else "deactivated"
        flash(f"{device.device_name} has been {state}.", "success")
        return redirect(url_for("devices"))

    @app.post("/devices/<int:device_id>/delete")
    def delete_device(device_id):
        device = db.get_or_404(Device, device_id)
        name = device.device_name
        db.session.delete(device)
        db.session.commit()
        flash(f"{name} and its monitoring history were deleted.", "success")
        return redirect(url_for("devices"))

    @app.get("/devices/<int:device_id>/history")
    def device_history(device_id):
        device = db.get_or_404(Device, device_id)
        checks = (
            MonitoringCheck.query
            .filter_by(device_id=device.id)
            .order_by(
                MonitoringCheck.checked_at.desc(),
                MonitoringCheck.id.desc(),
            )
            .limit(200)
            .all()
        )
        total, online, no_response, average_response = db.session.query(
            func.count(MonitoringCheck.id),
            func.sum(case(
                (MonitoringCheck.status == "online", 1),
                else_=0,
            )),
            func.sum(case(
                (MonitoringCheck.status == "no_response", 1),
                else_=0,
            )),
            func.avg(MonitoringCheck.response_time_ms).filter(
                MonitoringCheck.status == "online"
            ),
        ).filter(
            MonitoringCheck.device_id == device.id
        ).one()
        online = online or 0
        no_response = no_response or 0
        availability = online * 100 / total if total else None

        return render_template(
            "device_history.html",
            device=device,
            checks=checks,
            total_checks=total,
            successful_checks=online,
            no_response_checks=no_response,
            availability=availability,
            average_response=average_response,
        )

    @app.get("/reports")
    def reports():
        rows = db.session.query(
            Device,
            func.count(MonitoringCheck.id).label("total"),
            func.sum(case(
                (MonitoringCheck.status == "online", 1),
                else_=0,
            )).label("online"),
            func.sum(case(
                (MonitoringCheck.status == "no_response", 1),
                else_=0,
            )).label("no_response"),
            func.avg(MonitoringCheck.response_time_ms).filter(
                MonitoringCheck.status == "online"
            ).label("average_response"),
        ).outerjoin(
            MonitoringCheck,
            MonitoringCheck.device_id == Device.id,
        ).group_by(
            Device.id
        ).order_by(
            Device.device_name.asc()
        ).all()

        report_devices = []
        for device, total, online, no_response, average_response in rows:
            online = online or 0
            report_devices.append({
                "device": device,
                "total": total,
                "online": online,
                "no_response": no_response or 0,
                "availability": online * 100 / total if total else None,
                "average_response": average_response,
            })

        return render_template(
            "reports.html",
            report_devices=report_devices,
        )

    @app.get("/reports/export.csv")
    def export_report():
        def safe_cell(value):
            text_value = "" if value is None else str(value)
            if text_value.lstrip(" \t\r\n").startswith(("=", "+", "-", "@")):
                return "'" + text_value
            return text_value

        def generate_csv():
            buffer = io.StringIO(newline="")
            writer = csv.writer(buffer)

            def write_row(row):
                writer.writerow([safe_cell(value) for value in row])
                value = buffer.getvalue()
                buffer.seek(0)
                buffer.truncate(0)
                return value

            yield "\ufeff" + write_row([
                "check_id",
                "device_name",
                "ip_address",
                "status",
                "response_time_ms",
                "checked_at",
                "error_message",
            ])

            rows = db.session.query(
                MonitoringCheck,
                Device.device_name,
                Device.ip_address,
            ).join(
                Device,
                MonitoringCheck.device_id == Device.id,
            ).order_by(
                MonitoringCheck.checked_at.desc(),
                MonitoringCheck.id.desc(),
            ).yield_per(500)

            for check, device_name, ip_address in rows:
                yield write_row([
                    check.id,
                    device_name,
                    ip_address,
                    check.status,
                    check.response_time_ms,
                    check.checked_at.isoformat(),
                    check.error_message,
                ])

        return Response(
            stream_with_context(generate_csv()),
            mimetype="text/csv",
            headers={
                "Content-Disposition":
                    "attachment; filename=snms-monitoring-report.csv"
            },
        )

    @app.get("/api/monitoring-data")
    def monitoring_data():
        online = Device.query.filter_by(last_status="online").count()
        no_response = Device.query.filter_by(last_status="no_response").count()
        unknown = Device.query.filter_by(last_status="unknown").count()

        recent_checks = (
            db.session.query(MonitoringCheck, Device)
            .join(
                Device,
                MonitoringCheck.device_id == Device.id,
            )
            .filter(
                MonitoringCheck.status == "online",
                MonitoringCheck.response_time_ms.is_not(None),
            )
            .order_by(
                MonitoringCheck.checked_at.desc(),
                MonitoringCheck.id.desc(),
            )
            .limit(30)
            .all()
        )
        recent_checks.reverse()

        labels = []
        response_times = []
        device_names = []
        for check, device in recent_checks:
            labels.append(
                check.checked_at.strftime("%H:%M:%S")
                if check.checked_at else "Unknown"
            )
            response_times.append(float(check.response_time_ms))
            device_names.append(device.device_name)

        average_response = db.session.query(
            func.avg(MonitoringCheck.response_time_ms)
        ).filter(
            MonitoringCheck.status == "online",
            MonitoringCheck.response_time_ms.is_not(None),
        ).scalar()

        response = jsonify({
            "status_distribution": {
                "online": online,
                "no_response": no_response,
                "unknown": unknown,
            },
            "response_chart": {
                "labels": labels,
                "response_times": response_times,
                "devices": device_names,
            },
            "summary": {
                "total_devices": Device.query.count(),
                "active_devices": Device.query.filter_by(is_active=True).count(),
                "online_devices": online,
                "average_response": (
                    round(float(average_response), 2)
                    if average_response is not None else None
                ),
            },
        })
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/health")
    def health():
        """Report healthy only when a real SQLite query succeeds."""
        try:
            db.session.execute(text("SELECT 1"))
            return jsonify({
                "application": "SNMS-VT-2026",
                "status": "running",
                "database": "connected",
            }), 200
        except Exception:
            app.logger.exception("Database health check failed")
            db.session.rollback()
            return jsonify({
                "application": "SNMS-VT-2026",
                "status": "error",
                "database": "disconnected",
            }), 503

    return app


app = create_app()


if __name__ == "__main__":
    import logging

    from monitor import start_monitoring_worker

    # Bind to localhost only; do not expose the prototype to a wider network.
    logging.basicConfig(level=logging.INFO)
    monitor_thread, monitor_stop = start_monitoring_worker(app)
    try:
        app.run(
            host="127.0.0.1",
            port=5000,
            debug=True,
            use_reloader=False,
        )
    finally:
        monitor_stop.set()
