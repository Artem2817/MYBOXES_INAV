// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <stdbool.h>
#include <stdint.h>

typedef enum {
    MYBOX_BARO_STARTUP, MYBOX_BARO_PREFERRED, MYBOX_BARO_RESERVE,
    MYBOX_BARO_READ_GAP, MYBOX_BARO_NO_SOURCE, MYBOX_BARO_ALIGNMENT_REQUIRED
} myboxBaroReason_e;

typedef struct {
    bool present, valid;
    int32_t pressurePa, temperatureCentiC;
    float altitudeCm; // Pressure altitude plus the already calibrated INAV temperature correction.
} myboxBaroInput_t;

typedef struct {
    bool present, seen, qualified, valid;
    uint8_t good, bad;
    uint32_t lastValidMs, errors;
    int32_t pressurePa, temperatureCentiC;
    float altitudeCm;
} myboxBaroSensor_t;

typedef struct {
    myboxBaroSensor_t sensor[2];
    int8_t active;
    uint8_t preferred, alignedMask;
    bool outputReady, pairStarted, pairReady, compensationReady, referenceKnown, diverged, updated;
    uint32_t pairSinceMs, pairLastMs, alignmentMs, lastUpdateMs, switches, recoveries;
    uint16_t pairSamples;
    uint8_t windowCount, windowNext, inliers;
    float deltaWindowCm[64], pairSpreadCm;
    float pairDeltaCm, offsetCm[2];
    myboxBaroReason_e reason;
} myboxBaroManager_t;

void myboxBaroManagerInit(myboxBaroManager_t *state, uint8_t preferred);
void myboxBaroManagerUpdate(myboxBaroManager_t *state, const myboxBaroInput_t input[2],
                           uint32_t nowMs, uint8_t preferred, bool armed, bool compensationReady);
bool myboxBaroManagerHealthy(const myboxBaroManager_t *state, uint32_t nowMs);
uint8_t myboxBaroManagerAvailable(const myboxBaroManager_t *state, uint32_t nowMs);
const char *myboxBaroManagerReason(const myboxBaroManager_t *state);
