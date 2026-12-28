#pragma once
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdarg.h>

namespace oven {
constexpr uint32_t SAMPLE_MS = 1000;
constexpr uint32_t FAST_HOLD_MS = 15000;
constexpr int16_t CHANGE_TENTHS = 10; // 1.0 F, relative to last retained reading
constexpr int16_t HOT_ON = 1200, HOT_OFF = 1100;
constexpr int16_t INVALID = INT16_MIN;
constexpr size_t CAPACITY = 20;
constexpr size_t JSON_SIZE = 600; // including NUL; legacy Photon variable/event limit 622
enum Mode : uint8_t { Cool = 0, Warm = 1, Changing = 2, Cooling = 3, Idle = 4 };
inline uint32_t recordMs(Mode m) { return m == Idle ? 1800000 : m == Cooling ? 300000 : m == Changing ? 1000 : m == Warm ? 10000 : 60000; }
inline uint32_t publishMs(Mode m) { return m == Idle ? 1800000 : m == Cooling ? 300000 : m == Changing ? 5000 : m == Warm ? 30000 : 120000; }
struct Reading { int16_t temp[2]; uint16_t fault[2]; };
struct Point { uint32_t t; int16_t temp[2]; };
inline bool different(int16_t a, int16_t b) {
    if (a == INVALID || b == INVALID) return a != b;
    return abs(int(a) - int(b)) >= CHANGE_TENTHS;
}
inline bool appendJson(char* out, size_t capacity, size_t& used, const char* fmt, ...) {
    va_list args; va_start(args, fmt);
    int n = vsnprintf(out + used, capacity - used, fmt, args);
    va_end(args);
    if (n < 0 || size_t(n) >= capacity - used) return false;
    used += size_t(n); return true;
}
class Telemetry {
    Point ring[CAPACITY]{};
    size_t next = 0, count = 0;
    uint32_t lastRecord = 0, lastChange = 0;
    bool hot = false, fast = false, initialized = false;
    Reading previous{}, anchor{};
    int16_t low[2]{};
    bool cooling = false, heatingHold = false;
    uint32_t lastRise = 0;
    Mode current = Cool;
    uint32_t session = 0, sequence = 0;
    const Point& at(size_t i) const { return ring[(next + CAPACITY - count + i) % CAPACITY]; }
    void resetHistory(uint32_t epoch) {
        next = count = 0; session = epoch; sequence = 0;
    }
public:
    Mode mode() const { return current; }
    size_t size() const { return count; }
    uint32_t seq() const { return sequence; }
    // Called on every physical sample. No fabricated or backfilled readings.
    bool ingest(uint32_t now, uint32_t epoch, const Reading& r) {
        bool changed = false, falling = false, rising = false, faultChanged = false;
        const bool wasSlow = current == Cooling || current == Idle;
        const bool valid = r.temp[0] != INVALID && r.temp[1] != INVALID &&
                           !r.fault[0] && !r.fault[1];
        const bool under200 = valid && r.temp[0] < 2000 && r.temp[1] < 2000;
        const bool under100 = valid && r.temp[0] < 1000 && r.temp[1] < 1000;
        for (size_t i = 0; i < 2; ++i) {
            if (initialized) {
                faultChanged |= r.fault[i] != previous.fault[i] ||
                    (r.temp[i] == INVALID) != (previous.temp[i] == INVALID);
                if (r.temp[i] != INVALID && previous.temp[i] != INVALID) {
                    falling |= r.temp[i] < previous.temp[i];
                    rising |= int(r.temp[i]) - int(previous.temp[i]) >= CHANGE_TENTHS ||
                        (anchor.temp[i] != INVALID && int(r.temp[i]) - int(anchor.temp[i]) >= CHANGE_TENTHS);
                    if (wasSlow) {
                        if (r.temp[i] < low[i]) low[i] = r.temp[i];
                        rising |= int(r.temp[i]) - int(low[i]) >= CHANGE_TENTHS;
                    }
                }
            }
            if (initialized && (different(r.temp[i], previous.temp[i]) ||
                different(r.temp[i], anchor.temp[i]) || r.fault[i] != previous.fault[i]))
                changed = true;
        }
        if (!initialized || changed) { fast = true; lastChange = now; }
        if (fast && uint32_t(now - lastChange) >= FAST_HOLD_MS) fast = false;
        bool above = false;
        for (size_t i = 0; i < 2; ++i)
            if (r.temp[i] != INVALID && r.temp[i] >= (hot ? HOT_OFF : HOT_ON)) above = true;
        hot = above;
        Mode old = current;
        if (rising || faultChanged) {
            heatingHold = true;
            lastRise = now;
        }
        if (heatingHold && uint32_t(now - lastRise) >= FAST_HOLD_MS) heatingHold = false;
        if (!under200 || heatingHold) cooling = false;
        else if (falling) cooling = true;

        // Both probes must be cool; never throttle a warming oven or a fault transition.
        if (heatingHold) current = Changing;
        else if (under100) current = Idle;
        else if (under200 && cooling) current = Cooling;
        else current = fast ? Changing : hot ? Warm : Cool;
        const bool slow = current == Cooling || current == Idle;
        if (slow && !wasSlow) for (size_t i = 0; i < 2; ++i) low[i] = r.temp[i];
        previous = r;
        if (!initialized) anchor = r;
        initialized = true;
        // Continue sensing without a clock, but don't invent timestamps.
        if (!epoch) { if (count) resetHistory(0); anchor = r; return false; }
        if (count && epoch < at(count - 1).t) resetHistory(epoch);
        if (!count) session = epoch;
        if (count && (slow || !changed) && old == current && uint32_t(now - lastRecord) < recordMs(current))
            return false;
        // The UTC clock has whole-second resolution.
        if (count && epoch == at(count - 1).t) {
            ring[(next + CAPACITY - 1) % CAPACITY] = {epoch, {r.temp[0], r.temp[1]}};
        } else {
            ring[next] = {epoch, {r.temp[0], r.temp[1]}};
            next = (next + 1) % CAPACITY;
            if (count < CAPACITY) ++count;
            ++sequence;
        }
        anchor = r;
        lastRecord = now;
        return true;
    }
    // Paired rows: [age in seconds from t, Temp0 x10, Temp1 x10].
    // A failed channel is null, never zero or a stale substitute.
    bool encode(char* out, size_t capacity) const {
        if (!count || !capacity) return false;
        uint32_t latest = at(count - 1).t;
        // In an unusual long gap, allow dropping oldest rows rather than truncating JSON.
        for (size_t start = 0; start < count; ++start) {
            size_t used = 0;
            bool ok = appendJson(out, capacity, used, "{\"v\":1,\"t\":%lu,\"s\":%lu,\"q\":%lu,\"m\":%u,\"f\":[%u,%u],\"d\":[",
                (unsigned long)latest, (unsigned long)session, (unsigned long)sequence,
                unsigned(current), unsigned(previous.fault[0]), unsigned(previous.fault[1]));
            for (size_t i = start; ok && i < count; ++i) {
                const Point& p = at(i);
                char a[8], b[8];
                if (p.temp[0] == INVALID) snprintf(a, sizeof(a), "null");
                else snprintf(a, sizeof(a), "%d", int(p.temp[0]));
                if (p.temp[1] == INVALID) snprintf(b, sizeof(b), "null");
                else snprintf(b, sizeof(b), "%d", int(p.temp[1]));
                ok = appendJson(out, capacity, used, "%s[%lu,%s,%s]", i == start ? "" : ",",
                    (unsigned long)(latest - p.t), a, b);
            }
            if (ok && appendJson(out, capacity, used, "]}")) return true;
        }
        out[0] = 0; return false;
    }
};
}
