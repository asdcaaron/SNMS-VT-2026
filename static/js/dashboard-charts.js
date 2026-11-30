document.addEventListener("DOMContentLoaded", () => {
    const statusCanvas = document.getElementById("deviceStatusChart");
    const responseCanvas = document.getElementById("responseTimeChart");
    const updateStatus = document.getElementById("chartUpdateStatus");
    const statusEmpty = document.getElementById("deviceStatusEmpty");
    const responseEmpty = document.getElementById("responseTimeEmpty");

    if (!statusCanvas || !responseCanvas) {
        return;
    }

    let statusChart = null;
    let responseChart = null;
    let responseDeviceNames = [];
    let requestInProgress = false;

    function setText(id, value) {
        const element = document.getElementById(id);
        if (element) {
            element.textContent = value;
        }
    }

    async function loadMonitoringCharts() {
        if (requestInProgress) {
            return;
        }
        requestInProgress = true;

        try {
            const response = await fetch("/api/monitoring-data", {
                cache: "no-store"
            });
            if (!response.ok) {
                throw new Error("Could not retrieve monitoring data.");
            }

            const data = await response.json();
            const distribution = data.status_distribution;
            const statusValues = [
                distribution.online,
                distribution.no_response,
                distribution.unknown
            ];
            const summary = data.summary;

            setText("totalDevicesValue", summary.total_devices);
            setText("activeDevicesValue", summary.active_devices);
            setText("onlineDevicesValue", summary.online_devices);
            setText("noResponseDevicesValue", distribution.no_response);
            setText("unknownDevicesValue", distribution.unknown);
            setText(
                "averageResponseValue",
                summary.average_response === null
                    ? "--"
                    : `${Number(summary.average_response).toFixed(2)} ms`
            );

            if (typeof window.Chart !== "function") {
                throw new Error("Chart.js could not be loaded.");
            }

            if (statusEmpty) {
                statusEmpty.hidden = statusValues.reduce(
                    (total, value) => total + value,
                    0
                ) !== 0;
            }

            if (!statusChart) {
                statusChart = new window.Chart(statusCanvas, {
                    type: "doughnut",
                    data: {
                        labels: ["Online", "No Response", "Unknown"],
                        datasets: [{
                            data: statusValues,
                            backgroundColor: ["#16a34a", "#dc2626", "#94a3b8"],
                            borderWidth: 1
                        }]
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        plugins: {
                            legend: {
                                position: "bottom"
                            }
                        }
                    }
                });
            } else {
                statusChart.data.datasets[0].data = statusValues;
                statusChart.update();
            }

            const responseData = data.response_chart;
            responseDeviceNames = responseData.devices;
            if (responseEmpty) {
                responseEmpty.hidden = responseData.response_times.length !== 0;
            }

            if (!responseChart) {
                responseChart = new window.Chart(responseCanvas, {
                    type: "line",
                    data: {
                        labels: responseData.labels,
                        datasets: [{
                            label: "Response Time (ms)",
                            data: responseData.response_times,
                            borderColor: "#1689d4",
                            backgroundColor: "rgba(22, 137, 212, 0.12)",
                            fill: true,
                            tension: 0.3,
                            pointRadius: 3
                        }]
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        plugins: {
                            tooltip: {
                                callbacks: {
                                    afterLabel(context) {
                                        return "Device: " +
                                            responseDeviceNames[context.dataIndex];
                                    }
                                }
                            }
                        },
                        scales: {
                            y: {
                                beginAtZero: true,
                                title: {
                                    display: true,
                                    text: "Milliseconds (ms)"
                                }
                            },
                            x: {
                                title: {
                                    display: true,
                                    text: "Check time"
                                }
                            }
                        }
                    }
                });
            } else {
                responseChart.data.labels = responseData.labels;
                responseChart.data.datasets[0].data = responseData.response_times;
                responseChart.update();
            }

            if (updateStatus) {
                updateStatus.textContent =
                    "Charts updated: " + new Date().toLocaleTimeString();
            }
        } catch (error) {
            console.error("Dashboard chart error:", error);
            if (updateStatus) {
                updateStatus.textContent =
                    "Unable to load charts. Check the server and Chart.js connection.";
            }
        } finally {
            requestInProgress = false;
        }
    }

    loadMonitoringCharts();
    window.setInterval(loadMonitoringCharts, 30000);
});
