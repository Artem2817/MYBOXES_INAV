#!/usr/bin/env python3
"""Round-trip the production Blackbox writer, including every optional sensor set."""
from pathlib import Path
import ctypes
import random
import re
import subprocess
import sys
import tempfile


def function(text, name):
    match = re.search(r'^(?:static )?(?:void|int|uint8_t|uint32_t) '+name+r'\([^;]*?\)\s*\{', text, re.M)
    if not match:
        raise AssertionError('Missing production function: '+name)
    end=match.end(); depth=1
    while depth:
        if text[end]=='{': depth+=1
        if text[end]=='}': depth-=1
        end+=1
    return text[match.start():end]


def read_signed(stream, position):
    value=0; shift=0
    while True:
        byte=stream[position]; position+=1
        value|=(byte&127)<<shift
        if not byte&128: break
        shift+=7
        assert shift<=28
    return (value>>1)^-(value&1), position


def decode_groups(stream, count):
    result=[]; pos=0
    while len(result)<count:
        size=min(8,count-len(result))
        if size==1:
            value,pos=read_signed(stream,pos);result.append(value)
        else:
            mask=stream[pos];pos+=1
            for bit in range(size):
                if mask&(1<<bit):value,pos=read_signed(stream,pos)
                else:value=0
                result.append(value)
    assert pos==len(stream), 'Frame bytes left over: the next field would be misaligned'
    return result


root=Path(sys.argv[1]).resolve()
text=(root/'src/main/blackbox/blackbox.c').read_text()
encoding=(root/'src/main/blackbox/blackbox_encoding.c').read_text()
field=next(line for line in text.splitlines() if '{"accVib"' in line)
assert '.Ppredict = PREDICT(PREVIOUS)' in field
vibration=next(line.strip() for line in text.splitlines() if 'blackboxWriteSignedVB(blackboxCurrent->accVib -' in line)
start=text.index('    //Check for sensors that are updated periodically')
end=text.index('    //Since gyros, accs and motors',start)
collection=text[start:end]
array=re.search(r'int32_t deltas\[(\d+)\];',text).group()
assert int(re.search(r'\d+',array).group())>=9
conditions=['VBAT','AMPERAGE','MAG','BARO','PITOT','SURFACE','RSSI']
enums=', '.join('FLIGHT_LOG_FIELD_CONDITION_'+x for x in conditions)
metadata=[]
for line in text.splitlines():
    if '.Pencode = ENCODING(TAG8_8SVB)' in line:
        condition=re.search(r'(FLIGHT_LOG_FIELD_CONDITION_\w+)\},',line).group(1)
        metadata.append('{6,'+condition+'}')
assert len(metadata)==9
header_helper=function(text,'blackboxGetRssiEncoding')
production=function((root/'src/main/common/encoding.c').read_text(),'zigzagEncode')+'\n'+'\n'.join(function(encoding,x) for x in ['blackboxWriteUnsignedVB','blackboxWriteSignedVB','blackboxWriteTag8_8SVB'])
source='''#include <stdint.h>
#include <stddef.h>
#include "common/encoding.h"
#define USE_MAG
#define USE_BARO
#define USE_PITOT
#define USE_RANGEFINDER
#define XYZ_AXIS_COUNT 3
#define MIN(a,b) ((a)<(b)?(a):(b))
static unsigned char output[256];
static size_t used;
static void blackboxWrite(uint8_t value) { output[used++]=value; }
'''+production+'''
enum {'''+enums+'''};
typedef struct {int32_t vbat,amperage,magADC[3],BaroAlt,airSpeed,surfaceRaw,rssi; uint16_t accVib;} State;
static State current,last;
static State *blackboxCurrent=&current,*blackboxLast=&last;
static unsigned active;
static int testBlackboxCondition(int condition) { return (active>>condition)&1; }
enum {FLIGHT_LOG_FIELD_ENCODING_SIGNED_VB=0,FLIGHT_LOG_FIELD_ENCODING_TAG8_8SVB=6};
#define ENCODING(x) FLIGHT_LOG_FIELD_ENCODING_ ## x
#define ARRAYLEN(x) (sizeof(x)/sizeof((x)[0]))
typedef struct {uint8_t Pencode,condition;} blackboxDeltaFieldDefinition_t;
static const blackboxDeltaFieldDefinition_t blackboxMainFields[]={'''+','.join(metadata)+'''};
'''+header_helper+'''
uint8_t rssiEncoding(unsigned mask) { active=mask;return blackboxGetRssiEncoding(); }
static void fill(State *s,const int32_t *v) {
 s->vbat=v[0];s->amperage=v[1];s->magADC[0]=v[2];s->magADC[1]=v[3];s->magADC[2]=v[4];
 s->BaroAlt=v[5];s->airSpeed=v[6];s->surfaceRaw=v[7];s->rssi=v[8];
}
size_t collect(unsigned mask,const int32_t *now,const int32_t *before) {
 used=0;active=mask;fill(&current,now);fill(&last,before);
 '''+array+'\n'+collection+'''
 return used;
}
size_t legacy(const int32_t *values,int count) {
 used=0;blackboxWriteTag8_8SVB((int32_t *)values,count);return used;
}
size_t vibration(uint16_t now,uint16_t before) {
 used=0;current.accVib=now;last.accVib=before;
 '''+vibration+'''
 return used;
}
const unsigned char *bytes(void) { return output; }
'''

with tempfile.TemporaryDirectory(prefix='mybox-blackbox-') as tmp:
    path=Path(tmp);(path/'check.c').write_text(source)
    subprocess.run(['gcc','-std=c11','-Wall','-Wextra','-Werror','-shared','-fPIC','-I',str(root/'src/main'),str(path/'check.c'),'-o',str(path/'check.so')],check=True)
    lib=ctypes.CDLL(str(path/'check.so'))
    ptr=ctypes.POINTER(ctypes.c_int32)
    lib.collect.argtypes=[ctypes.c_uint,ptr,ptr];lib.collect.restype=ctypes.c_size_t
    lib.legacy.argtypes=[ptr,ctypes.c_int];lib.legacy.restype=ctypes.c_size_t
    lib.vibration.argtypes=[ctypes.c_uint16,ctypes.c_uint16];lib.vibration.restype=ctypes.c_size_t
    lib.bytes.restype=ctypes.POINTER(ctypes.c_ubyte)
    lib.rssiEncoding.argtypes=[ctypes.c_uint];lib.rssiEncoding.restype=ctypes.c_uint8
    output=lambda n:bytes(lib.bytes()[:n])
    values=lambda v:(ctypes.c_int32*len(v))(*v)
    rng=random.Random(743);cases=0
    # Every combination, zero/nonzero ninth fields and sign/byte-length boundaries.
    for mask in range(128):
        indexes=[i for condition,group in enumerate([[0],[1],[2,3,4],[5],[6],[7],[8]]) if mask&(1<<condition) for i in group]
        assert lib.rssiEncoding(mask)==(0 if len(indexes)>8 else 6)
        for repetition in range(40):
            before=[rng.randint(-100000,100000) for _ in range(9)]
            deltas=[rng.choice([0,0,1,-1,63,-64,64,-65,8191,-8192,8192,-8193,rng.randint(-1000000,1000000)]) for _ in range(9)]
            now=[a+b for a,b in zip(before,deltas)]
            expected=[deltas[i] for i in indexes]
            actual=output(lib.collect(mask,values(now),values(before)))
            assert decode_groups(actual,len(expected))==expected,(mask,expected,actual.hex())
            if len(expected)<=8:
                assert actual==output(lib.legacy(values(expected),len(expected))), 'Existing format changed'
            cases+=1
    samples=[0,65535,1,60000,23,23,1234,65534,0]
    for before,now in zip(samples,samples[1:]):
        payload=output(lib.vibration(now,before));delta,end=read_signed(payload,0)
        assert end==len(payload) and before+delta==now
    print(f'Blackbox: {cases} sensor combinations/patterns round-trip, 0–9 fields; existing 0–8 byte-identical; accVib PREVIOUS round-trip: OK')
