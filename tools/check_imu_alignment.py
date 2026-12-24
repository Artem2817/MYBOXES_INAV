#!/usr/bin/env python3
"""Verify the compiled INAV rotation rather than inferring FLIP from its name."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
checkout = Path(sys.argv[1])
target = (ROOT / "target/MYBOXH743MINI/target.h").read_text()
for symbol in ("IMU_ICM42605_ALIGN", "IMU_ICM45686_ALIGN"):
    assert re.search(r"^#define\s+" + symbol + r"\s+CW180_DEG_FLIP\b", target, re.M), symbol
assert re.search(r"^#define\s+MYBOX_MODULE_IMU_ALIGN\s+CW180_DEG\b", target, re.M)
enum = re.search(r"typedef enum\s*\{[^}]*\}\s*sensor_align_e;",
                 (checkout / "src/main/drivers/sensor.h").read_text()).group()
text = (checkout / "src/main/sensors/boardalignment.c").read_text()
start = text.index("void FAST_CODE applySensorAlignment(")
opening = text.index("{", start)
depth = 1
end = opening + 1
while depth:
    depth += (text[end] == "{") - (text[end] == "}")
    end += 1
function = text[start:end]
test = """
int main(void) {
    float src[3] = {1, 2, 3}, dest[3];
    applySensorAlignment(dest, src, CW180_DEG_FLIP);
    assert(dest[0] == 1 && dest[1] == -2 && dest[2] == -3);
    applySensorAlignment(src, src, CW180_DEG_FLIP);
    assert(src[0] == 1 && src[1] == -2 && src[2] == -3);
    applySensorAlignment(src, src, CW180_DEG_FLIP);
    assert(src[0] == 1 && src[1] == 2 && src[2] == 3);
    // Opposite PCB sides with aligned FPC: upper package = -X,+Y,-Z of lower.
    for (int axis=0;axis<3;axis++) for (int sign=-1;sign<=1;sign+=2) {
        float lower[3]={0,0,0}, upper[3], alignedLower[3], alignedUpper[3];
        lower[axis]=sign;
        upper[0]=-lower[0];upper[1]=lower[1];upper[2]=-lower[2];
        applySensorAlignment(alignedLower,lower,CW180_DEG_FLIP);
        applySensorAlignment(alignedUpper,upper,CW180_DEG);
        for(int i=0;i<3;i++) assert(alignedUpper[i]==alignedLower[i]);
    }
    return 0;
}
"""
with tempfile.TemporaryDirectory(prefix="mybox-alignment-") as tmp:
    source = Path(tmp) / "test.c"
    source.write_text("#include <stdint.h>\n#include <assert.h>\n#define FAST_CODE\n"
                      "enum {X=0,Y=1,Z=2};\n" + enum + "\n" + function + test)
    subprocess.run(["gcc", "-std=c11", "-Wall", "-Wextra", "-Werror", str(source),
                    "-o", str(Path(tmp) / "test")], check=True)
    subprocess.run([str(Path(tmp) / "test")], check=True)
print("Main IMUs: roll 180 = X,-Y,-Z; upper module yaw 180; six physical directions match via real INAV transform")
