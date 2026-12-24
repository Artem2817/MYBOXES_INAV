#!/usr/bin/env python3
"""Compile the production Vib barometer selector and exercise virtual paired SPA06 samples."""
from pathlib import Path
import subprocess
import sys
import tempfile

root=Path(__file__).resolve().parents[1]
test=r'''
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include "mybox_baro_manager.h"
static myboxBaroManager_t state;
static myboxBaroInput_t input[2];
static uint32_t now;
static float height;
static uint8_t preferred=1;
static void tick(bool p0,bool p1,bool armed) {
 now+=20;
 for(int i=0;i<2;i++){
  input[i].present=true;input[i].valid=i?p1:p0;
  input[i].pressurePa=100000-(int32_t)(height/8.4f);
  input[i].temperatureCentiC=i?4000:2000;
  input[i].altitudeCm=height+(i?150:0); // Deliberate fixed sensor bias.
 }
 myboxBaroManagerUpdate(&state,input,now,preferred,armed,false);
}
static void boot(uint32_t time){myboxBaroManagerInit(&state,1);now=time;height=0;preferred=1;}
static float output(void){assert(state.outputReady);return state.sensor[state.active].altitudeCm+state.offsetCm[state.active];}
int main(void){
 boot(0);preferred=0;
 for(int i=0;i<200;i++)tick(true,true,false);
 assert(state.active==0);
 boot(0);
 for(int i=0;i<200;i++)tick(true,true,false);
 assert(state.active==1 && state.pairReady && fabsf(output()-150)<.01f);
 for(int i=0;i<1000;i++){height+=2;tick(true,true,true);assert(state.active==1);assert(fabsf(output()-(height+150))<.01f);}
 tick(true,false,true);assert(!state.outputReady&&state.active==1); // One miss does not switch or publish cached data.
 tick(true,true,true);assert(state.outputReady&&state.active==1);
 for(int i=0;i<3;i++){height+=2;tick(true,false,true);}
 assert(state.active==0&&state.switches==1&&state.outputReady);assert(fabsf(output()-(height+150))<.01f);
 for(int i=0;i<1000;i++){height+=1;tick(true,true,true);assert(state.active==0);assert(fabsf(output()-(height+150))<.01f);} // No in-flight switch-back.
 for(int i=0;i<300;i++)tick(true,true,false);
 assert(state.active==1&&state.recoveries==1&&state.switches==2);
 for(int i=0;i<3;i++)tick(false,false,true);
 assert(!state.outputReady&&!myboxBaroManagerHealthy(&state,now)&&myboxBaroManagerAvailable(&state,now)==0);
 for(int i=0;i<5;i++){height+=3;tick(false,true,true);}
 assert(state.active==1&&state.outputReady);assert(fabsf(output()-(height+150))<.01f); // Same sensor/frame after both lost.
 assert(!myboxBaroManagerHealthy(&state,now+251)); // Task/DRDY stops: no false freshness.
 boot(0);
 for(int i=0;i<100;i++)tick(true,false,false);
 assert(state.active==0&&state.outputReady); // Cold backup only; starts its normal calibration frame.
 for(int i=0;i<500;i++)tick(true,true,true);
 assert(state.active==0);assert(fabsf(output()-height)<.01f);
 boot(0);
 for(int i=0;i<5;i++)tick(true,true,true);
 for(int i=0;i<3;i++)tick(true,false,true);
 assert(!state.outputReady&&state.reason==MYBOX_BARO_ALIGNMENT_REQUIRED); // No invented bias without healthy overlap.
 boot(0);
 for(int i=0;i<200;i++)tick(true,true,false);
 input[1].pressurePa=INT32_MAX;
 for(int i=0;i<3;i++){now+=20;myboxBaroManagerUpdate(&state,input,now,1,true,false);}
 assert(state.active==0&&state.outputReady); // Raw range invalid, not averaged.
 boot(0xfffff000U);
 for(int i=0;i<300;i++)tick(true,true,false);
 for(int i=0;i<3;i++)tick(true,false,true);
 assert(state.active==0&&state.outputReady); // millis wrap.
 boot(0);
 for(int i=0;i<100;i++){
   tick(true,true,false);
   input[0].temperatureCentiC=-3000;
   input[1].temperatureCentiC=-2000;
   myboxBaroManagerUpdate(&state,input,now,1,false,false);
 }
 assert(state.active==1); // Valid subzero compensation is not sensor failure.
 for(int i=0;i<3;i++){
   tick(true,true,true);input[1].altitudeCm=NAN;
   myboxBaroManagerUpdate(&state,input,now,1,true,false);
 }
 assert(!state.sensor[1].valid);
 // A small live discrepancy alone must never change a healthy source.
 boot(0);
 for(int i=0;i<400;i++){
  tick(true,true,true);input[1].altitudeCm+=i%2?10:-10;
  myboxBaroManagerUpdate(&state,input,now,1,true,false);assert(state.active==1||state.active==-1);
 }
 // A sudden disagreement invalidates the previously learned reserve mapping.
 boot(0);
 for(int i=0;i<200;i++)tick(true,true,false);
 tick(true,true,true);input[0].altitudeCm+=500;
 myboxBaroManagerUpdate(&state,input,now,1,true,false);
 assert(state.diverged);
 for(int i=0;i<3;i++){tick(true,false,true);}
 assert(!state.outputReady&&state.reason==MYBOX_BARO_ALIGNMENT_REQUIRED);
 // A long outage must not reuse an old bias for the other sensor.
 boot(0);
 for(int i=0;i<200;i++)tick(true,true,false);
 now+=11000;
 for(int i=0;i<5;i++)tick(true,false,true);
 assert(!state.outputReady&&state.reason==MYBOX_BARO_ALIGNMENT_REQUIRED);
 // A single fresh observation after a long task pause is not continuous health.
 boot(0);
 for(int i=0;i<200;i++)tick(true,true,false);
 now+=1000;tick(true,true,true);
 assert(!state.outputReady&&myboxBaroManagerAvailable(&state,now)==0&&!state.pairReady);
 boot(0);
 for(int i=0;i<200;i++)tick(true,true,false);
 tick(true,false,true);now+=1000;
 for(int i=0;i<5;i++)tick(true,false,true);
 assert(!state.outputReady&&state.reason==MYBOX_BARO_ALIGNMENT_REQUIRED);
 // Independent per-sensor noise, fixed 140cm bias, climb 2m/s, 25ms conversions.
 for(int period=25;period<=32;period+=7) for(int noise=20;noise<=40;noise+=10) for(unsigned seed=1;seed<=200;seed++){
  boot(0);unsigned random=seed;
  const int warm=8000/period;
  for(int n=0;n<warm+20;n++){
   now+=period;height+=5;
   for(int i=0;i<2;i++){
    random=random*1664525U+1013904223U;
    int error=(int)(random%(2*noise+1))-noise;
    input[i]=(myboxBaroInput_t){true,!(i==1&&n>=warm),100000-(int32_t)(height/8.4f),2000,height+(i?140:0)+error};
   }
   myboxBaroManagerUpdate(&state,input,now,1,true,false);
  }
  assert(state.active==0&&state.outputReady&&state.switches==1);
  assert(fabsf(output()-(height+140))<100);
 }
 // Datasheet operating pressure range is 300..1100 hPa on Vib.
 boot(0);
 for(int i=0;i<200;i++)tick(true,true,false);
 for(int i=0;i<3;i++){tick(true,true,true);input[1].pressurePa=25000;myboxBaroManagerUpdate(&state,input,now,1,true,false);assert(!state.sensor[1].valid);}
 input[1].pressurePa=115000;myboxBaroManagerUpdate(&state,input,now,1,true,false);assert(!state.sensor[1].valid);
 puts("SPA06 manager: startup/explicit preference, paired bias, climb, single misses, failover, no stale output, both loss/recovery, cold backup, unknown bias, raw validity, subzero, no chatter, wrap passed");
}
'''
with tempfile.TemporaryDirectory() as name:
 tmp=Path(name);(tmp/'platform.h').write_text('')
 (tmp/'test.c').write_text(test)
 subprocess.run(['gcc','-std=c11','-Wall','-Wextra','-Werror','-DUSE_MYBOX_VIB',
  '-I',str(tmp),'-I',str(root/'target/MYBOXH743MINI'),str(root/'target/MYBOXH743MINI/mybox_baro_manager.c'),
  str(tmp/'test.c'),'-lm','-o',str(tmp/'test')],check=True)
 subprocess.run([str(tmp/'test')],check=True)
