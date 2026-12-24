// SPDX-License-Identifier: GPL-3.0-or-later
#include "platform.h"
#ifdef USE_MYBOX_VIB
#include <math.h>
#include <string.h>
#include <stdlib.h>
#include "mybox_baro_manager.h"

// Single-shot conversions must actually complete; equal values can be genuine steady pressure.
#define BARO_FRESH_MS 250U
#define BARO_GOOD_SAMPLES 5U
#define BARO_BAD_SAMPLES 3U
#define BARO_ALIGN_MS 1500U
#define BARO_RETURN_MS 5000U
#define BARO_OFFSET_MAX_AGE_MS 10000U
#define BARO_DIVERGENCE_CM 120.0f
#define BARO_MAX_MAD_CM 60.0f
#define BARO_MAX_OFFSET_CM 10000.0f

static bool available(const myboxBaroSensor_t *sensor, uint32_t now)
{
    return sensor->present && sensor->seen && sensor->qualified && now - sensor->lastValidMs <= BARO_FRESH_MS;
}

uint8_t myboxBaroManagerAvailable(const myboxBaroManager_t *state, uint32_t now)
{
    return (available(&state->sensor[0], now) ? 1U : 0U) |
        (available(&state->sensor[1], now) ? 2U : 0U);
}

bool myboxBaroManagerHealthy(const myboxBaroManager_t *state, uint32_t now)
{
    return state->active >= 0 && available(&state->sensor[state->active], now);
}

void myboxBaroManagerInit(myboxBaroManager_t *state, uint8_t preferred)
{
    memset(state, 0, sizeof(*state));
    state->active = -1;
    state->preferred = preferred < 2 ? preferred : 1;
    state->reason = MYBOX_BARO_STARTUP;
}

static void observe(myboxBaroSensor_t *sensor, const myboxBaroInput_t *input, uint32_t now)
{
    if (sensor->seen && now - sensor->lastValidMs > BARO_FRESH_MS) {
        sensor->qualified = false;
        sensor->good = 0;
    }
    sensor->present = input->present;
    sensor->valid = input->present && input->valid && input->pressurePa >= 30000 && input->pressurePa <= 110000 &&
        input->temperatureCentiC >= -4000 && input->temperatureCentiC <= 8500 && isfinite(input->altitudeCm);
    if (sensor->valid) {
        sensor->seen = true;
        sensor->lastValidMs = now;
        sensor->pressurePa = input->pressurePa;
        sensor->temperatureCentiC = input->temperatureCentiC;
        sensor->altitudeCm = input->altitudeCm;
        sensor->bad = 0;
        if (sensor->good < BARO_GOOD_SAMPLES) {
            sensor->good++;
        }
        if (sensor->good >= BARO_GOOD_SAMPLES) {
            sensor->qualified = true;
        }
    } else {
        sensor->good = 0;
        if (sensor->bad < BARO_BAD_SAMPLES) {
            sensor->bad++;
        }
        if (sensor->errors != UINT32_MAX) {
            sensor->errors++;
        }
        if (!sensor->present || sensor->bad >= BARO_BAD_SAMPLES) {
            sensor->qualified = false;
        }
    }
    if (!sensor->seen || now - sensor->lastValidMs > BARO_FRESH_MS) {
        sensor->qualified = false;
    }
}

static int compare_float(const void *left, const void *right)
{
    const float a = *(const float *)left, b = *(const float *)right;
    return (a > b) - (a < b);
}

static float median(float *values, uint8_t count)
{
    qsort(values, count, sizeof(float), compare_float);
    return count & 1 ? values[count / 2] : 0.5f * (values[count / 2 - 1] + values[count / 2]);
}

static void clear_window(myboxBaroManager_t *state)
{
    state->pairStarted = state->pairReady = false;
    state->windowCount = state->windowNext = 0;
}

static void align_pair(myboxBaroManager_t *state, uint32_t now)
{
    if (state->active < 0 || !state->sensor[0].valid || !state->sensor[1].valid ||
        myboxBaroManagerAvailable(state, now) != 3) {
        clear_window(state);
        return;
    }
    const float delta = state->sensor[1].altitudeCm - state->sensor[0].altitudeCm;
    const float gate = fmaxf(BARO_DIVERGENCE_CM, 4.0f * state->pairSpreadCm);
    if (fabsf(delta) > BARO_MAX_OFFSET_CM ||
        (state->referenceKnown && fabsf(delta - state->pairDeltaCm) > gate)) {
        // Keep the last trusted reference, even through a long disagreement or read gap.
        // Never learn an abrupt new bias while the two sensors disagree.
        state->diverged = true;
        state->inliers = 0;
        clear_window(state);
        state->pairLastMs = now;
        return;
    }
    if (state->diverged) {
        if (++state->inliers >= BARO_GOOD_SAMPLES) {
            state->diverged = false;
        }
    }
    if (!state->pairStarted) {
        state->pairStarted = true;
        state->pairSinceMs = now;
        state->pairSamples = 0;
    }
    state->pairLastMs = now;
    state->deltaWindowCm[state->windowNext] = delta;
    state->windowNext = (state->windowNext + 1U) % 64U;
    if (state->windowCount < 64) {
        state->windowCount++;
    }
    if (state->pairSamples < UINT16_MAX) {
        state->pairSamples++;
    }
    if (state->windowCount < 32 || now - state->pairSinceMs < BARO_ALIGN_MS || state->diverged) {
        state->pairReady = false;
        return;
    }
    float sorted[64], deviations[64];
    memcpy(sorted, state->deltaWindowCm, state->windowCount * sizeof(float));
    const float centre = median(sorted, state->windowCount);
    for (uint8_t i = 0; i < state->windowCount; i++) {
        deviations[i] = fabsf(state->deltaWindowCm[i] - centre);
    }
    const float spread = median(deviations, state->windowCount);
    if (spread > BARO_MAX_MAD_CM) {
        state->pairReady = false;
        return;
    }
    // Robust window location + dispersion; isolated outliers cannot dominate the bias.
    float sum = 0;
    uint8_t count = 0;
    const float limit = fmaxf(BARO_DIVERGENCE_CM, 4.0f * spread);
    for (uint8_t i = 0; i < state->windowCount; i++) {
        if (fabsf(state->deltaWindowCm[i] - centre) <= limit) {
            sum += state->deltaWindowCm[i];
            count++;
        }
    }
    if (count < 32) {
        state->pairReady = false;
        return;
    }
    state->pairDeltaCm = sum / count;
    state->pairSpreadCm = spread;
    state->referenceKnown = state->pairReady = true;
    const uint8_t other = 1U - state->active;
    state->offsetCm[other] = state->offsetCm[state->active] +
        (state->active == 0 ? -state->pairDeltaCm : state->pairDeltaCm);
    state->alignedMask |= 1U << other;
    state->alignmentMs = now;
}

static bool aligned(const myboxBaroManager_t *state, uint8_t index, uint32_t now)
{
    return !state->diverged && (state->alignedMask & (1U << index)) && now - state->alignmentMs <= BARO_OFFSET_MAX_AGE_MS;
}

static void select_source(myboxBaroManager_t *state, uint8_t source, bool recovery)
{
    if (state->active >= 0 && state->active != source) {
        state->switches++;
        if (recovery) {
            state->recoveries++;
        }
    }
    state->active = source;
}

void myboxBaroManagerUpdate(myboxBaroManager_t *state, const myboxBaroInput_t input[2],
                           uint32_t now, uint8_t preferred, bool armed, bool compensationReady)
{
    state->outputReady = false;
    if (state->updated && now - state->lastUpdateMs > BARO_FRESH_MS) {
        clear_window(state);
        state->alignedMask = state->active >= 0 ? 1U << state->active : 0;
    }
    state->updated = true;
    state->lastUpdateMs = now;
    state->preferred = preferred < 2 ? preferred : 1;
    observe(&state->sensor[0], &input[0], now);
    observe(&state->sensor[1], &input[1], now);
    if (state->compensationReady != compensationReady) {
        // A newly established user temperature calibration changes the alignment frame.
        state->compensationReady = compensationReady;
        clear_window(state);
        state->referenceKnown = state->diverged = false;
        state->alignedMask = state->active >= 0 ? 1U << state->active : 0;
    }
    if (state->active < 0) {
        uint8_t source = state->preferred;
        if (!available(&state->sensor[source], now)) {
            source = 1U - source;
        }
        if (available(&state->sensor[source], now)) {
            select_source(state, source, false);
            state->offsetCm[source] = 0;
            state->alignedMask = 1U << source;
        }
    }
    align_pair(state, now);
    if (state->active < 0) {
        state->reason = MYBOX_BARO_NO_SOURCE;
        return;
    }
    if (!available(&state->sensor[state->active], now)) {
        const uint8_t other = 1U - state->active;
        if (available(&state->sensor[other], now) && state->sensor[other].valid) {
            if (aligned(state, other, now)) {
                select_source(state, other, false);
            } else {
                state->reason = MYBOX_BARO_ALIGNMENT_REQUIRED;
                return;
            }
        } else {
            state->reason = MYBOX_BARO_NO_SOURCE;
            return;
        }
    }
    if (!armed && state->active != state->preferred && state->pairReady &&
        now - state->pairSinceMs >= BARO_RETURN_MS && aligned(state, state->preferred, now)) {
        select_source(state, state->preferred, true);
    }
    state->outputReady = state->sensor[state->active].valid;
    state->reason = !state->outputReady ? MYBOX_BARO_READ_GAP :
        state->active == state->preferred ? MYBOX_BARO_PREFERRED : MYBOX_BARO_RESERVE;
}

const char *myboxBaroManagerReason(const myboxBaroManager_t *state)
{
    static const char *const names[] = { "STARTUP", "PREFERRED", "RESERVE", "READ GAP", "NO SOURCE", "ALIGNMENT REQUIRED" };
    return state->reason < sizeof(names) / sizeof(names[0]) ? names[state->reason] : "UNKNOWN";
}
#endif
