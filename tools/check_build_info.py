#!/usr/bin/env python3
"""Exercise production CLI text, version dates and Blackbox metadata on the host."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from build_info import FIELDS, header


def function(text, signature):
    start = text.index(signature); brace = text.index('{', start); end = brace+1; depth = 1
    while depth:
        depth += (text[end]=='{')-(text[end]=='}'); end += 1
    return text[start:end]


root = Path(sys.argv[1]).resolve()
info = json.loads((root/'build-mybox/mybox-build-info.json').read_text())
assert (root/'src/main/build/mybox_build_info.h').read_text() == header(info)
cli = (root/'src/main/fc/cli.c').read_text()
for name, prefix in [('cliStatus', ''), ('cliVersion', '# ')]:
    body = function(cli, 'static void '+name+'(char *cmdline)')
    assert 'cliMyboxBuildInfo('+json.dumps(prefix)+');' in body
    assert 'FC_FIRMWARE_NAME' in body and 'FC_VERSION_STRING' in body
helper = function(cli, 'static void cliMyboxBuildInfo(const char *prefix)')
blackbox = (root/'src/main/blackbox/blackbox.c').read_text()
metadata = re.findall(r'^\s*(BLACKBOX_PRINT_HEADER_LINE\("MYBOX [^\n]+);$', blackbox, re.M)
assert len(metadata) == len(FIELDS)
with tempfile.TemporaryDirectory(prefix='mybox-build-identity-') as folder:
    work=Path(folder)
    source='''#include <stdio.h>
#include <stdarg.h>
#include "build/version.h"
#include "build/mybox_build_info.h"
static void cliPrintLinef(const char *fmt, ...) {
    va_list args; va_start(args, fmt); vprintf(fmt, args); va_end(args); puts("");
}
'''+helper+'''
#define BLACKBOX_PRINT_HEADER_LINE(name, fmt, ...) printf("H %s:" fmt "\\n", name, __VA_ARGS__)
int main(void) {
    printf("STD: %s %s\\n", buildDate, buildTime);
    cliMyboxBuildInfo("# ");
    cliMyboxBuildInfo("");
'''+ '\n'.join(line+';' for line in metadata)+'''
    return 0;
}
'''
    (work/'check.c').write_text(source)
    for target in ['MYBOXH743MINI','MYBOXH743MINIV2','MYBOXH743MINIV2VIB_BENCH']:
        binary=work/target
        subprocess.run(['gcc','-std=c11','-Wall','-Wextra','-Werror','-D'+target,
                        '-D__TARGET__="'+target+'"','-D__REVISION__="'+info['upstream_commit'][:8]+'"',
                        '-I',str(root/'src/main'),str(work/'check.c'),str(root/'src/main/build/version.c'),'-o',str(binary)],check=True)
        output=subprocess.check_output([str(binary)],text=True)
        assert 'STD: '+info['build_date']+' '+info['build_time']+'\n' in output
        assert '# '+info['release']+' / '+info['branch'] in output
        assert '\n'+info['release']+' / '+info['branch'] in output
        lines={line[2:].split(':',1)[0]:line.split(':',1)[1] for line in output.splitlines() if line.startswith('H ')}
        assert lines == {name:info[key] for name,(_,key) in FIELDS.items()}
        assert all(len(line.encode())+1<=64 for line in output.splitlines() if line.startswith('H '))
    (root/'build-mybox/mybox-build-info-output.txt').write_text(output)
    print('Build identity: version/status output, UTC dates and all 8 Blackbox H records match on all three targets; standard INAV version retained: OK')
