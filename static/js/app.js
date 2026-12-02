"use strict";

// =========================================================
// THERMOGUARD AI
// Sistema inteligente de monitoreo de temperatura
// =========================================================

// Obtener elementos HTML por ID
const $ = (id) => document.getElementById(id);


// =========================================================
// CONFIGURACIÓN VISUAL
// =========================================================

const palette = {
    blue: "#5b8cff",
    cyan: "#32c6c8",
    red: "#f16c78",
    grid: "rgba(145,165,195,.13)",
    text: "#8d9bb2"
};


// =========================================================
// INSTANCIAS DE CHART.JS
// =========================================================

let monitorChartInstance = null;
let mainChartInstance = null;
let analyticsChartInstance = null;


// =========================================================
// CONFIGURACIÓN DE ZONAS
// =========================================================

const zones = [
    "Recepción",
    "Almacenamiento",
    "Despacho"
];


// =========================================================
// CONSULTAR DATOS DEL SERVIDOR
// =========================================================

async function getJSON(url) {

    const response = await fetch(url);

    if (response.status === 401) {
        window.location.href = "/login";
        throw new Error("La sesión ha expirado.");
    }

    if (!response.ok) {
        throw new Error("No se pudo consultar el servidor.");
    }

    return response.json();
}


// =========================================================
// OPCIONES GENERALES DE GRÁFICOS
// =========================================================

function chartOptions() {

    return {
        responsive: true,

        maintainAspectRatio: false,

        plugins: {
            legend: {
                display: false
            },

            tooltip: {
                mode: "index",
                intersect: false
            }
        },

        scales: {
            x: {
                grid: {
                    display: false
                },

                ticks: {
                    color: palette.text,
                    maxTicksLimit: 8
                }
            },

            y: {
                grid: {
                    color: palette.grid
                },

                ticks: {
                    color: palette.text
                }
            }
        }
    };
}


// =========================================================
// CREAR O REEMPLAZAR UN GRÁFICO
// =========================================================

function createChart(canvas, currentInstance, config) {

    if (!canvas || typeof Chart === "undefined") {
        return currentInstance;
    }

    if (currentInstance instanceof Chart) {
        currentInstance.destroy();
    }

    return new Chart(canvas.getContext("2d"), config);
}


// =========================================================
// DASHBOARD PRINCIPAL
// =========================================================

async function loadMainChart() {

    const canvas = $("mainChart");

    if (!canvas) return;

    try {

        const rows = await getJSON("/api/readings");

        mainChartInstance = createChart(
            canvas,
            mainChartInstance, {
                type: "line",

                data: {
                    labels: rows.map(r =>
                        new Date(r.created_at).toLocaleTimeString([], {
                            hour: "2-digit",
                            minute: "2-digit"
                        })
                    ),

                    datasets: [{
                        label: "Temperatura °C",

                        data: rows.map(r => r.temperature),

                        borderColor: palette.blue,

                        backgroundColor: "rgba(91,140,255,.12)",

                        fill: true,

                        tension: 0.35,

                        pointRadius: 3,

                        pointBackgroundColor: palette.cyan
                    }]
                },

                options: chartOptions()
            }
        );

    } catch (error) {

        console.error(
            "Error en gráfico del Dashboard:",
            error
        );
    }
}


// =========================================================
// GRÁFICO DE ANALÍTICA
// =========================================================

async function loadAnalyticsChart() {

    const canvas = $("analyticsChart");

    if (!canvas) return;

    try {

        const rows = await getJSON("/api/readings");

        analyticsChartInstance = createChart(
            canvas,
            analyticsChartInstance, {
                type: "line",

                data: {
                    labels: rows.map((r, i) => i + 1),

                    datasets: [{
                        label: "Temperatura °C",

                        data: rows.map(r => r.temperature),

                        borderColor: palette.cyan,

                        backgroundColor: "rgba(50,198,200,.1)",

                        fill: true,

                        tension: 0.25,

                        pointRadius: 2
                    }]
                },

                options: chartOptions()
            }
        );

    } catch (error) {

        console.error(
            "Error en gráfico de analítica:",
            error
        );
    }
}


// =========================================================
// MENSAJES DEL FORMULARIO
// =========================================================

function showFormMessage(message, type = "success") {

    const msg = $("formMessage");

    if (!msg) return;

    msg.textContent = message;

    msg.className = "inline-message " + type;
}


// =========================================================
// VALIDACIÓN DEL FORMULARIO
// =========================================================

function validateReading(zone, temperature, humidity) {

    if (!zones.includes(zone)) {
        throw new Error("Selecciona una zona válida.");
    }

    if (temperature === "" || !Number.isFinite(Number(temperature))) {
        throw new Error("Introduce una temperatura válida.");
    }

    if (humidity === "" || !Number.isFinite(Number(humidity))) {
        throw new Error("Introduce una humedad válida.");
    }

    const temp = Number(temperature);
    const hum = Number(humidity);

    if (temp < -50 || temp > 100) {
        throw new Error(
            "La temperatura debe estar entre -50 y 100 °C."
        );
    }

    if (hum < 0 || hum > 100) {
        throw new Error(
            "La humedad debe estar entre 0 y 100 %."
        );
    }

    return {
        zone,
        temperature: temp,
        humidity: hum
    };
}


// =========================================================
// REGISTRO MANUAL DE LECTURAS
// =========================================================

async function saveManualReading() {

    const form = $("readingForm");

    if (!form || form.dataset.saving === "true") {
        return;
    }

    const zoneInput = $("zone");
    const temperatureInput = $("temperature");
    const humidityInput = $("humidity");

    if (!zoneInput || !temperatureInput || !humidityInput) {
        showFormMessage(
            "No se encontraron todos los campos del formulario.",
            "error"
        );
        return;
    }

    let reading;

    try {

        reading = validateReading(
            zoneInput.value,
            temperatureInput.value.trim(),
            humidityInput.value.trim()
        );

    } catch (error) {

        showFormMessage(error.message, "error");

        return;
    }

    const submitButton = form.querySelector(
        'button[type="submit"], button:not([type])'
    );

    form.dataset.saving = "true";

    if (submitButton) {
        submitButton.disabled = true;
        submitButton.dataset.originalText =
            submitButton.textContent;

        submitButton.textContent = "Guardando...";
    }

    showFormMessage(
        "Guardando lectura en THERMOGUARD AI...",
        "success"
    );

    try {

        const response = await fetch("/api/manual", {

            method: "POST",

            headers: {
                "Content-Type": "application/json"
            },

            body: JSON.stringify(reading)
        });

        const data = await response.json();

        if (response.status === 401) {
            window.location.href = "/login";
            return;
        }

        if (!response.ok || !data.ok) {

            throw new Error(
                data.error || "No se pudo guardar la lectura."
            );
        }

        // El servidor confirma que la lectura fue guardada.
        // Flask ya preparó el mensaje flash para el Dashboard.

        if (data.redirect) {

            // Redirección automática al Dashboard.
            window.location.assign(data.redirect);

            return;
        }

        throw new Error(
            "La lectura se guardó, pero no se recibió la dirección del Dashboard."
        );

    } catch (error) {

        console.error(
            "Error guardando lectura:",
            error
        );

        showFormMessage(
            error.message || "Ocurrió un error al guardar.",
            "error"
        );

    } finally {

        form.dataset.saving = "false";

        if (submitButton) {

            submitButton.disabled = false;

            submitButton.textContent =
                submitButton.dataset.originalText ||
                "Guardar lectura";
        }
    }
}


// =========================================================
// ACTUALIZAR ESTADOS DE LAS ZONAS
// =========================================================

async function updateZoneStatus() {

    const statusContainer = $("zoneStatus");

    if (!statusContainer) return;

    const all = await getJSON("/api/readings");

    const latestByZone = {};

    // Identificar la última lectura de cada zona
    all.forEach(reading => {

        latestByZone[reading.zone] = reading;

    });

    statusContainer.innerHTML = zones.map(zone => {

        const last = latestByZone[zone];

        const status = last ?
            String(last.status).toLowerCase() :
            "";

        return `
            <div class="zone-item">

                <div>
                    <b>${zone}</b>

                    <small>
                        ${
                            last
                                ? new Date(last.created_at).toLocaleString()
                                : "Sin datos"
                        }
                    </small>
                </div>

                <strong>
                    ${
                        last
                            ? Number(last.temperature).toFixed(1) + " °C"
                            : "—"
                    }
                </strong>

                <span class="state ${status}">
                    ${last ? last.status : "SIN DATOS"}
                </span>

            </div>
        `;

    }).join("");
}


// =========================================================
// ACTUALIZAR GRÁFICO DE MONITOREO
// =========================================================

async function refreshMonitorChart() {

    const zoneChart = $("chartZone");

    const canvas = $("monitorChart");

    if (!zoneChart || !canvas) return;

    const zone = zoneChart.value;

    const rows = await getJSON(
        "/api/readings?zone=" + encodeURIComponent(zone)
    );

    monitorChartInstance = createChart(

        canvas,

        monitorChartInstance,

        {
            type: "line",

            data: {

                labels: rows.map(r =>
                    new Date(r.created_at).toLocaleTimeString([], {
                        hour: "2-digit",
                        minute: "2-digit"
                    })
                ),

                datasets: [{

                    label: "Temperatura °C",

                    data: rows.map(r => r.temperature),

                    borderColor: palette.blue,

                    backgroundColor: "rgba(91,140,255,.12)",

                    fill: true,

                    tension: 0.3,

                    pointRadius: 3,

                    pointBackgroundColor: palette.cyan

                }]
            },

            options: chartOptions()
        }
    );
}


// =========================================================
// ACTUALIZAR TODO EL MONITOREO
// =========================================================

async function refreshMonitor() {

    try {

        await refreshMonitorChart();

        await updateZoneStatus();

    } catch (error) {

        console.error(
            "Error actualizando monitoreo:",
            error
        );
    }
}


// =========================================================
// SISTEMA DE MONITOREO
// =========================================================

async function initMonitor() {

    const form = $("readingForm");

    if (!form) return;

    const zoneChart = $("chartZone");

    // Evitar registrar dos veces el mismo evento
    if (form.dataset.initialized === "true") {
        return;
    }

    form.dataset.initialized = "true";

    // Registro manual
    form.addEventListener("submit", async(event) => {

        event.preventDefault();

        await saveManualReading();

    });


    // =====================================================
    // SIMULACIÓN DE SENSORES
    // =====================================================

    const simulateBtn = $("simulateBtn");

    if (simulateBtn) {

        simulateBtn.addEventListener("click", () => {

            const temperature = (
                21 + Math.random() * 8
            ).toFixed(1);

            const humidity = (
                45 + Math.random() * 25
            ).toFixed(1);

            $("temperature").value = temperature;

            $("humidity").value = humidity;

            form.requestSubmit();

        });

    }


    // =====================================================
    // SIMULACIÓN AUTOMÁTICA
    // =====================================================

    const autoBtn = $("autoBtn");

    let timer = null;

    if (autoBtn) {

        autoBtn.addEventListener("click", () => {

            if (timer) {

                clearInterval(timer);

                timer = null;

                autoBtn.textContent = "Activar automático";

                autoBtn.classList.remove("active-toggle");

            } else {

                autoBtn.textContent = "Detener automático";

                autoBtn.classList.add("active-toggle");

                timer = setInterval(() => {

                    if (
                        document.visibilityState === "visible" &&
                        form.dataset.saving !== "true"
                    ) {

                        if (simulateBtn) {
                            simulateBtn.click();
                        }

                    }

                }, 5000);

            }

        });

    }


    // =====================================================
    // CAMBIO DE ZONA
    // =====================================================

    if (zoneChart) {

        zoneChart.addEventListener(
            "change",
            refreshMonitor
        );

    }


    // Primera actualización
    await refreshMonitor();

}


// =========================================================
// INICIALIZACIÓN GENERAL
// =========================================================

document.addEventListener("DOMContentLoaded", () => {

    // Dashboard
    loadMainChart();

    // Analítica
    loadAnalyticsChart();

    // Monitoreo
    initMonitor();

});