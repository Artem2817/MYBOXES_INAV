// SPDX-License-Identifier: GPL-3.0-or-later
#include "platform.h"

#ifdef USE_MYBOX_V2_SENSORS
#include "mybox_sensors.h"
#include "mybox_heater_control.h"
#include "drivers/time.h"
#include "common/maths.h"
#include "config/parameter_group_ids.h"
#include "drivers/accgyro/accgyro_icm42670.h"
#include "drivers/accgyro/accgyro_icm45686.h"
#include "drivers/io.h"
#include "fc/settings.h"
#include "sensors/gyro.h"
#ifdef USE_MYBOX_VIB
#include "sensors/acceleration.h"
#include "mybox_imu_failover.h"
#endif

PG_REGISTER_WITH_RESET_TEMPLATE(myboxSensorConfig_t, myboxSensorConfig, PG_MYBOX_SENSOR_CONFIG, 0);
PG_RESET_TEMPLATE(myboxSensorConfig_t, myboxSensorConfig,
    .heaterTargetC = SETTING_MYBOX_HEATER_TARGET_DEFAULT,
#ifdef USE_MYBOX_VIB
    .barometerIndex = SETTING_MYBOX_BARO_TO_USE_DEFAULT,
#endif
);

enum {
    ICM45686_ID_REGISTER = 0x72,
    ICM45686_ID = 0xe9,
    ICM42670_ID_REGISTER = 0x75,
    ICM42670_ID = 0x67,
};

// PA15 is independent of motor/servo timers and the RCIN TIM2 time base.
static IO_t heaterIO;
static myboxHeaterControl_t heaterControl;
static bool imuValid[2];
static int16_t imuTemperature[2];
static uint8_t activeImu;
#ifdef USE_MYBOX_VIB
static gyroDev_t standbyGyro;
static accDev_t standbyAcc;
static bool standbyPresent;
#endif

#ifndef USE_MYBOX_VIB
static bool myboxImuResponds(uint8_t index)
{
    const bool module = index == 1;
    busDevice_t *device = busDeviceOpen(BUSTYPE_SPI, module ? DEVHW_ICM42670 : DEVHW_ICM45686, index);
    uint8_t id;
    return device && busRead(device, module ? ICM42670_ID_REGISTER : ICM45686_ID_REGISTER, &id)
        && id == (module ? ICM42670_ID : ICM45686_ID);
}

#endif

#ifdef USE_MYBOX_VIB
void myboxHeaterOnImuSelection(uint8_t index)
{
    if (index != 1) {
        myboxHeaterInhibitForReserve(&heaterControl);
        if (heaterIO) IOLo(heaterIO);
    }
}
#endif

void myboxSensorsInit(void)
{
#ifdef USE_MYBOX_VIB
    activeImu = myboxActiveImuIndex();
    const uint8_t standbyImu = activeImu == 1 ? 0 : 1;
    standbyGyro.imuSensorToUse = standbyImu;
    standbyAcc.imuSensorToUse = standbyImu;
    const bool gyroDetected = standbyImu == 1 ? icm45686GyroDetect(&standbyGyro) : icm42670GyroDetect(&standbyGyro);
    if (gyroDetected) {
        standbyGyro.lpf = GYRO_LPF_256HZ;
        standbyGyro.requestedSampleIntervalUs = 625;
        standbyGyro.initFn(&standbyGyro);
        standbyPresent = standbyImu == 1 ? icm45686AccDetect(&standbyAcc) : icm42670AccDetect(&standbyAcc);
        if (standbyPresent) {
            standbyAcc.initFn(&standbyAcc);
        }
    }
#endif
#ifdef USE_MYBOX_VIB
    myboxImuAttach(myboxActiveGyroDevice(), &acc.dev, &standbyGyro, &standbyAcc, standbyPresent);
#endif
    heaterIO = IOGetByTag(IO_TAG(PA15));
    IOInit(heaterIO, OWNER_SYSTEM, RESOURCE_OUTPUT, 0);
    IOConfigGPIO(heaterIO, IOCFG_OUT_PP);
    IOLo(heaterIO);
#ifdef USE_MYBOX_VIB
    myboxHeaterOnImuSelection(activeImu);
#endif
}

bool myboxImuSample(uint8_t index, int16_t *temperatureDeciC)
{
    if (index >= 2 || !imuValid[index]) {
        return false;
    }
    *temperatureDeciC = imuTemperature[index];
    return true;
}

void myboxSensorsUpdate(void)
{
    if (activeImu >= 2) {
        return;
    }
#ifdef USE_MYBOX_VIB
    activeImu = myboxActiveImuIndex();
    imuValid[activeImu] = gyroReadTemperature();
    if (imuValid[activeImu]) imuTemperature[activeImu] = gyroGetTemperature();
    const uint8_t otherImu = 1U - activeImu;
    imuValid[otherImu] = myboxImuTemperature(otherImu, &imuTemperature[otherImu]);
    const uint8_t heatedImu = 1; // Only the isolated ICM-45686 has a heater.
    myboxHeaterOnImuSelection(activeImu);
    imuValid[heatedImu] = imuValid[heatedImu] && activeImu == heatedImu && myboxImuIsHealthy();
#else
    imuValid[activeImu] = myboxImuResponds(activeImu) && gyroReadTemperature();
    if (imuValid[activeImu]) imuTemperature[activeImu] = gyroGetTemperature();
    const uint8_t heatedImu = 0;
#endif

    if (heaterIO) {
        const bool on = myboxHeaterControlUpdate(&heaterControl, millis(), imuValid[heatedImu],
            imuTemperature[heatedImu], myboxSensorConfig()->heaterTargetC);
        IOWrite(heaterIO, on);
    }
}

void myboxHeaterGetStatus(myboxHeaterStatus_t *status)
{
    status->targetC = myboxSensorConfig()->heaterTargetC;
    status->temperatureDeciC = heaterControl.temperatureDeciC;
    status->outputDeciPercent = (uint16_t)(heaterControl.output * 10.0f + 0.5f);
    status->state = (uint8_t)heaterControl.state;
    status->pinOn = heaterControl.pinOn;
}
#endif
