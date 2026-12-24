#!/usr/bin/env python3
"""Prove the approved Vib barometer change preserves the ordinary preprocessed code."""
from pathlib import Path
import hashlib,json,re,subprocess,sys

PROFILES={'mini-v2':('USE_BARO','USE_MYBOX_V2_SENSORS','USE_BARO_SPL06','SPL06_USE_SPA06'),
          'mini-v1':('USE_BARO','USE_BARO_SPL06')}

def preprocess_digest(text,defines):
    text=re.sub(r'^\s*#include.*$','',text,flags=re.M)
    output=subprocess.check_output(['gcc','-E','-P','-x','c',*['-D'+d for d in defines],'-'],input=text,text=True)
    tokens=re.findall(r'"(?:\\.|[^"\\])*"|[A-Za-z_]\w*|\d+(?:\.\d*)?|\S',output)
    return hashlib.sha256(json.dumps(tokens,separators=(',',':')).encode()).hexdigest()

def verify(root):
    record=json.loads(Path(__file__).with_name('dev101-baro-profile-baseline.json').read_text())
    text=(Path(root)/record['source_path']).read_text()
    assert hashlib.sha256(text.encode()).hexdigest()==record['approved_vib_source_sha256'],'Unreviewed barometer source change'
    for name,defines in PROFILES.items():
        assert preprocess_digest(text,defines)==record['non_vib_preprocessed_sha256'][name], 'Non-Vib barometer behavior changed: '+name
    return record

if __name__=='__main__':
    verify(Path(sys.argv[1]))
    print('Approved Vib barometer source pinned; ordinary Mini1.2 and Mini1.1 preprocessed tokens unchanged from the verified axes1 snapshot')
