// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <stdbool.h>
#include <stdint.h>

// Same defaults as MYBOX Mini v2 ArduPilot: AP_BoardConfig_config.h / AC_PI.
#define MYBOX_HEATER_P 200.0f
#define MYBOX_HEATER_I 0.3f
#define MYBOX_HEATER_IMAX 70.0f

typedef enum {
    MYBOX_HEATER_DISABLED,
    MYBOX_HEATER_ACTIVE,
    MYBOX_HEATER_INVALID_SENSOR,
    MYBOX_HEATER_TEMP_LIMIT,
    MYBOX_HEATER_RESERVE,
} myboxHeaterState_e;

typedef struct {
    float integrator;
    float proportional;
    float output;
    float sum;
    uint32_t lastControlMs;
    uint32_t randomState;
    uint16_t samples;
    int16_t temperatureDeciC;
    uint8_t targetC;
    bool started;
    bool pinOn;
    bool reserveInhibited;
    myboxHeaterState_e state;
} myboxHeaterControl_t;

static inline float myboxHeaterConstrain(float value, float low, float high)
{
    return value < low ? low : value > high ? high : value;
}

static inline void myboxHeaterReset(myboxHeaterControl_t *heater)
{
    heater->integrator = 0;
    heater->proportional = 0;
    heater->output = 0;
    heater->sum = 0;
    heater->samples = 0;
    heater->started = false;
    heater->pinOn = false;
}

// Latched for this boot: fresh temperature cannot re-enable the module heater on reserve.
static inline void myboxHeaterInhibitForReserve(myboxHeaterControl_t *heater)
{
    heater->reserveInhibited = true;
    myboxHeaterReset(heater);
    heater->state = MYBOX_HEATER_RESERVE;
}

static inline bool myboxHeaterControlUpdate(myboxHeaterControl_t *heater, uint32_t nowMs,
    bool valid, int16_t temperatureDeciC, uint8_t targetC)
{
    if (heater->reserveInhibited) {
        myboxHeaterInhibitForReserve(heater);
        return false;
    }
    if (heater->targetC != targetC) {
        myboxHeaterReset(heater);
        heater->targetC = targetC;
    }
    heater->temperatureDeciC = temperatureDeciC;
    if (targetC == 0 || targetC > 45 || !valid || temperatureDeciC < -400 || temperatureDeciC >= 500) {
        myboxHeaterReset(heater);
        heater->state = targetC == 0 || targetC > 45 ? MYBOX_HEATER_DISABLED :
            !valid || temperatureDeciC < -400 ? MYBOX_HEATER_INVALID_SENSOR : MYBOX_HEATER_TEMP_LIMIT;
        return false;
    }
    heater->state = MYBOX_HEATER_ACTIVE;
    heater->sum += temperatureDeciC * 0.1f;
    heater->samples++;
    const uint32_t elapsed = nowMs - heater->lastControlMs;
    if (!heater->started || elapsed >= 100U) {
        const float measured = heater->sum / heater->samples;
        const float dt = heater->started ? myboxHeaterConstrain(elapsed * 0.001f, 0, 0.5f) : 0;
        const float error = targetC - measured;
        // ArduPilot AC_PI::update: a nonnegative integrator, then P + I, output 0..100%.
        heater->integrator = myboxHeaterConstrain(heater->integrator + MYBOX_HEATER_I * error * dt, 0, MYBOX_HEATER_IMAX);
        heater->proportional = MYBOX_HEATER_P * error;
        heater->output = myboxHeaterConstrain(heater->proportional + heater->integrator, 0, 100);
        heater->sum = 0;
        heater->samples = 0;
        heater->lastControlMs = nowMs;
        heater->started = true;
    }
    // Like ArduPilot's GPIO heater, avoid coherent one-second current pulses.
    // This PRNG is only pulse-density dithering, not a source of flight or security data.
    uint32_t random = heater->randomState ? heater->randomState : (nowMs | 1U);
    random ^= random << 13;
    random ^= random >> 17;
    random ^= random << 5;
    heater->randomState = random;
    heater->pinOn = heater->output >= 100 ||
        (heater->output > 0 && (random & 0xffffU) < (uint32_t)(heater->output * 65536.0f / 100.0f));
    return heater->pinOn;
}
