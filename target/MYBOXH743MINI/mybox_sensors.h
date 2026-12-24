// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "config/parameter_group.h"

typedef struct {
    uint8_t heaterTargetC;
    uint8_t barometerIndex;
} myboxSensorConfig_t;

PG_DECLARE(myboxSensorConfig_t, myboxSensorConfig);

#ifdef USE_MYBOX_VIB
typedef struct {
    int8_t active;
    uint8_t availableMask, alignedMask;
    bool pairReady, outputReady, diverged;
    uint32_t switches, recoveries, errors[2], ageMs[2], alignmentAgeMs;
    float offsetCm[2], pairSpreadCm;
    const char *reason;
} myboxBaroStatus_t;
int8_t myboxActiveBarometerIndex(void);
bool myboxBarometerUpdateReady(void);
void myboxBarometerGetStatus(myboxBaroStatus_t *status);
void myboxHeaterOnImuSelection(uint8_t index);
#endif

void myboxSensorsInit(void);
void myboxSensorsUpdate(void);
bool myboxImuSample(uint8_t index, int16_t *temperatureDeciC);
bool myboxBarometerSample(uint8_t index, int32_t *pressurePa);


typedef struct {
    int16_t temperatureDeciC;
    uint16_t outputDeciPercent;
    uint8_t targetC;
    uint8_t state;
    bool pinOn;
} myboxHeaterStatus_t;

void myboxHeaterGetStatus(myboxHeaterStatus_t *status);
