import subprocess, sys
s = '461QNFD3XD43Q'
p = 'com.pxkf.qodroid.aurorajit'
data = b'{"execute":"qmp_capabilities"}\n{"execute":"screendump","arguments":{"filename":"win11/now.ppm"}}\n'
r = subprocess.run(['adb','-s',s,'shell','-T',
    'run-as ' + p + ' sh -c ' + repr('nc -w 5 -U files/qmp.sock')],
    input=data, capture_output=True, timeout=15)
print(r.stdout.decode()[-200:])
raw = subprocess.run(['adb','-s',s,'exec-out',
    'run-as ' + p + ' cat files/win11/now.ppm'], capture_output=True, timeout=15).stdout
sys.path.insert(0, r'C:\Users\33043\OneDrive\Desktop\临时\hqodroid\AuroraVM-fork\tests\aurorajit')
from check_winpe import png
from pathlib import Path
Path(r'C:\Users\33043\OneDrive\Desktop\临时\hqodroid\AuroraVM-fork\build\windows\now.png').write_bytes(png(raw))
print('saved', len(raw))
