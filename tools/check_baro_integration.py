#!/usr/bin/env python3
"""Exercise real barometer/task/calibration paths with two virtual SPA06 devices."""
from pathlib import Path
import re,subprocess,sys,tempfile
root=Path(__file__).resolve().parents[1]
checkout=Path(sys.argv[1])
source=(checkout/'src/main/sensors/barometer.c').read_text()
def function(text,signature):
 start=text.index(signature);brace=text.index('{',start);end=brace+1;depth=1
 while depth:
  depth+=(text[end]=='{')-(text[end]=='}');end+=1
 return text[start:end]
header=re.sub(r'^#(?:include|pragma).*$', '',(root/'target/MYBOXH743MINI/mybox_sensors.h').read_text(),flags=re.M)
prefix=r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <math.h>
#include <string.h>
#include "mybox_baro_manager.h"
#ifndef USE_MYBOX_VIB
#define USE_MYBOX_VIB
#endif
#define USE_MYBOX_V2_SENSORS
#define PG_DECLARE(...)
#define BARO_AUTODETECT 0
#define BARO_SPL06 1
#define SENSOR_INDEX_BARO 0
#define SENSOR_BARO 1
#define SENSOR_TEMP_CAL_COMPLETE 2
#define CALIBRATING_BARO_TIME_MS 100
#define CENTIDEGREES_TO_DEGREES(x) ((x)*0.01f)
#define CENTIDEGREES_TO_DECIDEGREES(x) ((x)/10)
#define LOG_DEBUG(...)
#define ARMING_FLAG(x) armed
#define TASK_SELF 0
typedef uint32_t timeUs_t;
typedef int baroSensor_e;
static uint32_t clockMs;
static bool armed,mask;
static uint32_t millis(void){return clockMs;}
static uint8_t detectedSensors[1];
static bool sensors(int x){(void)x;return mask;}
static void sensorsSet(int x){(void)x;mask=true;}
typedef struct {uint8_t tag;}descriptor_t;
typedef struct {descriptor_t *descriptorPtr;}busDevice_t;
typedef struct baroDev_s {
 busDevice_t *busDev;
 bool (*get_ut)(struct baroDev_s*),(*start_ut)(struct baroDev_s*);
 bool (*get_up)(struct baroDev_s*),(*start_up)(struct baroDev_s*);
 bool (*calculate)(struct baroDev_s*,int32_t*,int32_t*);
 uint32_t up_delay,ut_delay;
}baroDev_t;
typedef struct{baroDev_t dev;int32_t baroPressure,baroTemperature,BaroAlt;}baro_t;
static baro_t baro;
static struct{int baro_hardware;float baro_calibration_tolerance,baro_temp_correction;}baroConfig;
#define barometerConfig() (&baroConfig)
static struct{int calibrationState;float correctionFactor;int16_t referenceTemp;}sensor_comp_data[1];
typedef struct{unsigned count;bool complete;float zero;}zeroCalibrationScalar_t;
static zeroCalibrationScalar_t zeroCalibration;
static float baroGroundAltitude,baroGroundPressure=101325;
static unsigned calibrationStarts,navUpdates;
static int32_t navAltitude;
static void zeroCalibrationStartS(zeroCalibrationScalar_t*s,int ms,float tolerance,bool flag){(void)ms;(void)tolerance;(void)flag;s->complete=false;s->count=0;calibrationStarts++;}
static bool zeroCalibrationIsCompleteS(zeroCalibrationScalar_t*s){return s->complete;}
static bool zeroCalibrationIsSuccessfulS(zeroCalibrationScalar_t*s){return s->complete;}
static void zeroCalibrationAddValueS(zeroCalibrationScalar_t*s,float p){s->count++;s->zero=p;if(s->count>=5)s->complete=true;}
static void zeroCalibrationGetZeroS(zeroCalibrationScalar_t*s,float*p){*p=s->zero;}
static float applySensorTempCompensation(int16_t t,float alt,int index){(void)alt;(void)index;return baroConfig.baro_temp_correction?sensor_comp_data[0].correctionFactor*(sensor_comp_data[0].referenceTemp-t)*.01f:0;}
static bool present[2]={true,true},ready[2]={true,true},tempReady[2]={true,true};
static int32_t pressure[2]={100000,100020},temperature[2]={2000,4000};
static unsigned reads[2];
static descriptor_t desc[2]={{0},{1}};
static busDevice_t bus[2]={{&desc[0]},{&desc[1]}};
static bool start(baroDev_t*d){return present[d->busDev->descriptorPtr->tag];}
static bool getT(baroDev_t*d){return start(d)&&tempReady[d->busDev->descriptorPtr->tag];}
static bool getP(baroDev_t*d){reads[d->busDev->descriptorPtr->tag]++;return start(d)&&ready[d->busDev->descriptorPtr->tag];}
static bool calculate(baroDev_t*d,int32_t*p,int32_t*t){uint8_t i=d->busDev->descriptorPtr->tag;*p=pressure[i];*t=temperature[i];return true;}
static bool spl06DetectTag(baroDev_t*d,uint8_t i){if(!present[i])return false;*d=(baroDev_t){&bus[i],getT,start,getP,start,calculate,16000,16000};return true;}
static bool baroDetect(baroDev_t*d,int requested){(void)requested;bool ok=spl06DetectTag(d,0);if(ok){detectedSensors[0]=BARO_SPL06;sensorsSet(1);}return ok;}
static bool baroIsHealthy(void);
static int32_t baroCalculateAltitude(void);
static float altitudeToPressure(float);
static void rescheduleTask(int task,uint32_t us){(void)task;assert(us==16000);}
static void updatePositionEstimator_BaroTopic(uint32_t us){(void)us;navUpdates++;navAltitude=baroCalculateAltitude();}
'''
block_start=source.index('#ifdef USE_MYBOX_V2_SENSORS\ntypedef struct')
block_end=source.index('\nbool baroInit',block_start)
block=source[block_start:block_end]
enum=re.search(r'typedef enum \{\s*BAROMETER_NEEDS_SAMPLES[\s\S]*?\} barometerState_e;',source).group()
names=['bool baroInit(', 'uint32_t baroUpdate(', 'static float pressureToAltitude(', 'float altitudeToPressure(',
       'bool baroIsCalibrationComplete(', 'void baroStartCalibration(', 'int32_t baroCalculateAltitude(', 'bool baroIsHealthy(']
# pressureToAltitude's forward declaration precedes its implementation; select the actual definition.
functions=[]
for name in names:
 text=source[source.index('static float pressureToAltitude(const float pressure)\n{'):] if name.startswith('static float pressureToAltitude') else source
 functions.append(function(text,name))
task=function((checkout/'src/main/fc/fc_tasks.c').read_text(),'void taskUpdateBaro(')
tests=r'''
static void cycle(void){clockMs+=16;taskUpdateBaro(clockMs*1000);unsigned n=navUpdates;clockMs+=16;taskUpdateBaro(clockMs*1000);assert(navUpdates==n||navUpdates==n+1);}
int main(void){
 config.barometerIndex=1;baroConfig.baro_hardware=BARO_AUTODETECT;
 baroConfig.baro_temp_correction=1.5f;sensor_comp_data[0].calibrationState=SENSOR_TEMP_CAL_COMPLETE;
 sensor_comp_data[0].referenceTemp=4000;sensor_comp_data[0].correctionFactor=1.5f;
 assert(baroInit());baroStartCalibration();
 for(int i=0;i<120;i++)cycle();
 assert(baroIsCalibrationComplete()&&myboxActiveBarometerIndex()==1);
 assert(reads[0]==reads[1]&&reads[0]>100);assert(calibrationStarts==1);
 armed=true;
 for(int i=0;i<100;i++){pressure[0]--;pressure[1]--;cycle();}
 int32_t before=navAltitude;
 unsigned count=navUpdates;ready[1]=false;cycle();assert(navUpdates==count);assert(myboxActiveBarometerIndex()==1);
 ready[1]=true;cycle();assert(myboxActiveBarometerIndex()==1);
 ready[1]=false;for(int i=0;i<3;i++)cycle();
 assert(myboxActiveBarometerIndex()==0&&navUpdates>count);
 assert(abs(navAltitude-before)<=2);assert(calibrationStarts==1); // No switch jump or calibration restart.
 unsigned old0=reads[0],old1=reads[1];
 ready[1]=true;for(int i=0;i<200;i++)cycle();
 assert(myboxActiveBarometerIndex()==0&&reads[0]>old0&&reads[1]>old1); // Both continue; no armed return.
 armed=false;for(int i=0;i<200;i++)cycle();assert(myboxActiveBarometerIndex()==1);
 ready[0]=ready[1]=false;count=navUpdates;
 for(int i=0;i<30;i++)cycle();
 assert(!baroIsHealthy()&&myboxActiveBarometerIndex()==-1&&navUpdates==count);
 int32_t raw;assert(!myboxBarometerSample(0,&raw)&&!myboxBarometerSample(1,&raw));
 ready[1]=true;for(int i=0;i<5;i++)cycle();
 assert(myboxActiveBarometerIndex()==1&&navUpdates>count&&calibrationStarts==1);
 assert(abs(navAltitude-before)<=2);
 myboxBaroStatus_t status;myboxBarometerGetStatus(&status);
 assert(status.switches==2&&status.recoveries==1&&status.errors[0]&&status.errors[1]);
 clockMs+=300;assert(!baroIsHealthy()); // No task / no ready data cannot remain healthy.
 puts("Real barometer/task: both polled, missing conversions never refresh navigation, bias-aligned fallback, no calibration reset, no armed return, both-loss and recovery, raw diagnostics, freshness passed");
}
'''
with tempfile.TemporaryDirectory() as name:
 tmp=Path(name);(tmp/'platform.h').write_text('')
 body=prefix+header+'\nstatic myboxSensorConfig_t config;\n#define myboxSensorConfig() (&config)\n'+block+enum+'\n'.join(functions)+task+tests
 (tmp/'test.c').write_text(body.replace('#include <stdio.h>','#include <stdio.h>\n#include <stdlib.h>'))
 subprocess.run(['gcc','-std=c11','-Wall','-Wextra','-Werror','-DUSE_MYBOX_VIB',
  '-Wno-unused-function','-I',str(tmp),'-I',str(root/'target/MYBOXH743MINI'),
  str(root/'target/MYBOXH743MINI/mybox_baro_manager.c'),str(tmp/'test.c'),'-lm','-o',str(tmp/'test')],check=True)
 subprocess.run([str(tmp/'test')],check=True)
