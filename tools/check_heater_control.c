// SPDX-License-Identifier: GPL-3.0-or-later
#include <assert.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "mybox_heater_control.h"

// AC_PI::update from MYBOXES_Ardupilot libraries/AC_PID/AC_PI.cpp:
// PI integrates ki * error * dt into [0, imax], adds kp * error.
static float apReference(float *integrator, float measured, float target, float dt)
{
    const float err = target - measured;
    *integrator += 0.3f * err * dt;
    *integrator = fminf(fmaxf(*integrator, 0), 70);
    return fminf(fmaxf(200 * err + *integrator, 0), 100);
}

int main(void)
{
    myboxHeaterControl_t h = {0};
    assert(myboxHeaterControlUpdate(&h, 0, true, 250, 40));
    assert(h.output == 100); // Full cold-start power; the previous 20% ceiling is gone.
    myboxHeaterControlUpdate(&h, 10, false, 250, 40);
    assert(h.output == 0 && h.integrator == 0 && !h.pinOn && h.state == MYBOX_HEATER_INVALID_SENSOR);
    myboxHeaterControlUpdate(&h, 20, true, 500, 40);
    assert(h.output == 0 && h.state == MYBOX_HEATER_TEMP_LIMIT);
    myboxHeaterControlUpdate(&h, 30, true, -401, 40);
    assert(h.output == 0 && h.state == MYBOX_HEATER_INVALID_SENSOR);
    myboxHeaterControlUpdate(&h, 40, true, 250, 0);
    assert(h.output == 0 && h.state == MYBOX_HEATER_DISABLED);
    myboxHeaterControlUpdate(&h, 50, true, 250, 46);
    assert(h.output == 0 && h.state == MYBOX_HEATER_DISABLED);

    // Compare the actual controller with the ArduPilot PI law at the same control cadence.
    memset(&h, 0, sizeof(h));
    float apI = 0;
    for (unsigned step = 0; step < 3000; step++) {
        int16_t temperature = step < 300 ? 250 : step < 500 ? 390 : step < 1500 ? 400 : 401;
        myboxHeaterControlUpdate(&h, step * 100, true, temperature, 40);
        const float expected = apReference(&apI, temperature * 0.1f, 40, step ? 0.1f : 0);
        assert(fabsf(h.output - expected) < 0.005f);
        assert(fabsf(h.integrator - apI) < 0.005f);
    }
    assert(h.integrator >= 0 && h.integrator <= 70);
    myboxHeaterControlUpdate(&h, 300010, true, 250, 35);
    assert(h.integrator == 0); // Setpoint changes do not inherit the previous integral.
    assert(h.output == 100);

    // Same 10 Hz controller behavior with ten measurements per update and timestamp wrap.
    memset(&h, 0, sizeof(h));
    uint32_t now = UINT32_MAX - 200;
    myboxHeaterControlUpdate(&h, now, true, 390, 40);
    for (unsigned i = 0; i < 10000; i++) {
        now += 10;
        myboxHeaterControlUpdate(&h, now, true, 390, 40);
        assert(isfinite(h.output) && h.output >= 0 && h.output <= 100);
        assert(h.samples <= 10);
    }

    // At the target, the integral supplies holding power rather than forcing zero output.
    memset(&h, 0, sizeof(h));
    myboxHeaterControlUpdate(&h, 0, true, 400, 40);
    h.integrator = 50;
    unsigned on = 0;
    for (unsigned i = 1; i <= 20000; i++) {
        on += myboxHeaterControlUpdate(&h, i * 10, true, 400, 40);
    }
    assert(h.output == 50 && on > 9500 && on < 10500);
    for (unsigned i = 0; i < 100; i++) {
        assert(!myboxHeaterControlUpdate(&h, 201000 + i * 10, true, 450, 40));
    }

    // A thermal plant exercises warmup and sustained temperature regulation.
    memset(&h, 0, sizeof(h));
    float temperature = 20;
    float lastMean = 0;
    for (unsigned i = 0; i < 120000; i++) {
        int16_t deciC = (int16_t)lroundf(temperature * 10);
        const bool output = myboxHeaterControlUpdate(&h, i * 10, true, deciC, 40);
        temperature += ((output ? 3.0f : 0) - 0.02f * (temperature - 20)) / 5.0f * 0.01f;
        assert(isfinite(temperature) && temperature < 50);
        if (i >= 110000) lastMean += temperature / 10000;
    }
    assert(fabsf(lastMean - 40) < 0.5f);
    myboxHeaterControlUpdate(&h, 1200010, false, 400, 40);
    assert(!h.pinOn && h.output == 0 && h.integrator == 0);
    puts("Heater: ArduPilot PI parity, 0..100% power, target hold, faults, pulse density, timer wrap and thermal model passed");
    return 0;
}
