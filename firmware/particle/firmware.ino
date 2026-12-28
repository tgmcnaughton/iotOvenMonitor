#include "Particle.h"
#include <Adafruit_MAX31856.h>
#include "OvenTelemetry.h"
#include <math.h>
#include <string.h>

SYSTEM_THREAD(ENABLED);
// Preserved from the working original Photon installation.
STARTUP(WiFi.selectAntenna(ANT_EXTERNAL));

Adafruit_MAX31856 maxthermo0(12); // A2 chip select, hardware SPI
Adafruit_MAX31856 maxthermo1(11); // A1 chip select, hardware SPI
oven::Telemetry telemetry;
char ovenData[oven::JSON_SIZE] = "{\"v\":1,\"d\":[]}";
char encoded[oven::JSON_SIZE];
uint32_t lastSample = 0, lastAttempt = 0, lastPublished = 0;
oven::Mode publishedMode = oven::Cool;
bool sampled = false, attempted = false, published = false, wasConnected = false;

void readProbe(Adafruit_MAX31856& probe, int16_t& temp, uint16_t& fault) {
    const float f = probe.readThermocoupleTemperature() * 1.8f + 32.0f;
    fault = probe.readFault();
    if (!fault && (!isfinite(f) || f < -400.0f || f > 2500.0f)) fault = 256;
    temp = fault ? oven::INVALID : (int16_t)lroundf(f * 10.0f);
}

void setup() {
    Serial.begin(115200);
    maxthermo0.begin();
    maxthermo0.setThermocoupleType(MAX31856_TCTYPE_K);
    maxthermo1.begin();
    maxthermo1.setThermocoupleType(MAX31856_TCTYPE_K);
    Particle.variable("ovenData", ovenData);
}

void loop() {
    uint32_t now = millis();
    if (!sampled || uint32_t(now - lastSample) >= oven::SAMPLE_MS) {
        sampled = true;
        lastSample = now; // no catch-up loop after a delay
        oven::Reading r;
        readProbe(maxthermo0, r.temp[0], r.fault[0]);
        readProbe(maxthermo1, r.temp[1], r.fault[1]);
        uint32_t epoch = Time.isValid() ? (uint32_t)Time.now() : 0;
        if (telemetry.ingest(millis(), epoch, r) &&
            telemetry.encode(encoded, sizeof(encoded))) {
            // Build a complete JSON document before updating the registered variable.
            memcpy(ovenData, encoded, strlen(encoded) + 1);
        }
        if (!epoch) strcpy(ovenData, "{\"v\":1,\"d\":[]}");
    }

    now = millis();
    bool connected = Particle.connected();
    if (!connected) { wasConnected = false; return; }
    if (!wasConnected) { published = false; wasConnected = true; }
    if (!telemetry.size() || !Time.isValid()) return;
    // Limit retries and transitions too. An event contains the latest overlapping history.
    if (attempted && uint32_t(now - lastAttempt) < 5000) return;
    bool due = !published || telemetry.mode() != publishedMode ||
        uint32_t(now - lastPublished) >= oven::publishMs(telemetry.mode());
    if (!due) return;
    lastAttempt = now;
    attempted = true;
    if (Particle.publish("oven-data", ovenData, PRIVATE)) {
        lastPublished = now;
        publishedMode = telemetry.mode();
        published = true;
    }
}
