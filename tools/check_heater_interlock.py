#!/usr/bin/env python3
"""Exercise production sensor/heater integration with virtual IMU and GPIO backends."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

target = Path(sys.argv[1]) / 'src/main/target/MYBOXH743MINI'
def stripped(path):
    return re.sub(r'^\s*#(?:include|pragma).*$', '', path.read_text(), flags=re.M)

prefix = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define USE_MYBOX_V2_SENSORS
#define USE_MYBOX_VIB
#define PG_DECLARE(...)
#define PG_REGISTER_WITH_RESET_TEMPLATE(...)
#define PG_RESET_TEMPLATE(...)
#define IO_TAG(p) (p)
#define PA15 15
#define OWNER_SYSTEM 0
#define RESOURCE_OUTPUT 0
#define IOCFG_OUT_PP 0
#define GYRO_LPF_256HZ 0
typedef struct gyroDev_s {
    uint8_t imuSensorToUse, lpf;
    unsigned requestedSampleIntervalUs;
    void (*initFn)(struct gyroDev_s *);
} gyroDev_t;
typedef struct accDev_s { uint8_t imuSensorToUse; void (*initFn)(struct accDev_s *); } accDev_t;
typedef unsigned IO_t;
static struct { accDev_t dev; } acc;
static gyroDev_t primary;
static uint8_t selected;
static bool healthy, temperatureValid, lateTemperature, gpio;
static unsigned clockMs, lowWrites;
static IO_t IOGetByTag(unsigned tag) { assert(tag == PA15); return 1; }
static void IOInit(IO_t io, unsigned a, unsigned b, unsigned c) { (void)io;(void)a;(void)b;(void)c; }
static void IOConfigGPIO(IO_t io, unsigned cfg) { (void)io;(void)cfg; }
static void IOLo(IO_t io) { assert(io == 1);gpio=false;lowWrites++; }
static void IOWrite(IO_t io, bool on) { assert(io == 1);gpio=on; }
static uint32_t millis(void) { return clockMs; }
static uint8_t myboxActiveImuIndex(void) { return selected; }
static gyroDev_t *myboxActiveGyroDevice(void) { return &primary; }
static bool gyroReadTemperature(void) { return temperatureValid; }
static int16_t gyroGetTemperature(void) { return 250; }
static bool myboxImuTemperature(uint8_t index, int16_t *value) { (void)index;*value=250;return lateTemperature; }
static bool myboxImuIsHealthy(void) { return healthy; }
static void myboxImuAttach(gyroDev_t *g, accDev_t *a, const gyroDev_t *s, const accDev_t *b, bool p) { (void)g;(void)a;(void)s;(void)b;(void)p; }
static bool icm45686GyroDetect(gyroDev_t *d) { (void)d;return false; }
static bool icm42670GyroDetect(gyroDev_t *d) { (void)d;return false; }
static bool icm45686AccDetect(accDev_t *d) { (void)d;return false; }
static bool icm42670AccDetect(accDev_t *d) { (void)d;return false; }
'''
tests = r'''
static void boot(uint8_t active) {
    memset(&heaterControl,0,sizeof(heaterControl));
    memset(imuValid,0,sizeof(imuValid));
    selected=active;healthy=true;temperatureValid=true;lateTemperature=true;
    config.heaterTargetC=40;clockMs=0;gpio=false;lowWrites=0;
    myboxSensorsInit();
    assert(!gpio);
}
static void off(void) {
    myboxHeaterStatus_t status;
    myboxHeaterGetStatus(&status);
    assert(!gpio && !status.pinOn && status.outputDeciPercent==0);
    assert(heaterControl.integrator==0 && heaterControl.sum==0 && heaterControl.samples==0 && !heaterControl.started);
}
int main(void) {
    boot(1);myboxSensorsUpdate();assert(gpio && heaterControl.output==100);
    heaterControl.integrator=55;
    selected=0;
    // Called synchronously by the real selection path, before the next sensor task.
    unsigned writes=lowWrites;myboxHeaterOnImuSelection(0);
    assert(lowWrites>writes);off();assert(heaterControl.state==MYBOX_HEATER_RESERVE);
    for (unsigned i=0;i<1000;i++) { clockMs+=10;myboxSensorsUpdate();off(); }
    assert(temperatureValid && lateTemperature); // Both temperature paths still succeed.
    config.heaterTargetC=0;myboxSensorsUpdate();off();
    config.heaterTargetC=40;myboxSensorsUpdate();off();
    selected=1;myboxHeaterOnImuSelection(1);myboxSensorsUpdate();off(); // No re-enable within the boot.

    boot(0);myboxSensorsUpdate();off();assert(heaterControl.state==MYBOX_HEATER_RESERVE);
    selected=1;myboxSensorsUpdate();off();
    boot(1);myboxSensorsUpdate();assert(gpio); // A real restart clears the latch.
    healthy=false;myboxSensorsUpdate();off();assert(heaterControl.state==MYBOX_HEATER_INVALID_SENSOR);
    healthy=true;temperatureValid=false;myboxSensorsUpdate();off();
    temperatureValid=true;myboxSensorsUpdate();assert(gpio);
    config.heaterTargetC=0;myboxSensorsUpdate();off();assert(heaterControl.state==MYBOX_HEATER_DISABLED);
    puts("Vib heater integration: immediate PA15 low, PI reset, stale/late temperature, cold reserve boot, restart, primary data loss, temperature loss and target 0 passed");
}
'''
header = stripped(target / 'mybox_sensors.h')
source = stripped(target / 'mybox_sensors.c')
with tempfile.TemporaryDirectory(prefix='mybox-heater-interlock-') as name:
    work = Path(name)
    code = prefix + header + '''
static myboxSensorConfig_t config;
static const myboxSensorConfig_t *myboxSensorConfig(void) { return &config; }
''' + '#include "mybox_heater_control.h"\n' + source + tests
    (work / 'check.c').write_text(code)
    subprocess.run(['gcc', '-std=c11', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                    '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                    '-I', str(target), str(work / 'check.c'), '-lm', '-o', str(work / 'check')], check=True)
    subprocess.run([str(work / 'check')], check=True)
