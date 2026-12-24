import subprocess, time
s = '461QNFD3XD43Q'
p = 'com.pxkf.qodroid.aurorajit'
time.sleep(30)
data = b'{"execute":"qmp_capabilities"}\n{"execute":"screendump","arguments":{"filename":"win11/fix_check.ppm"}}\n'
r = subprocess.run(['adb','-s',s,'shell','-T',
    'run-as ' + p + ' sh -c ' + repr('nc -w 5 -U files/qmp.sock')],
    input=data, capture_output=True, timeout=15)
print(r.stdout.decode()[-100:])
raw = subprocess.run(['adb','-s',s,'exec-out',
    'run-as ' + p + ' cat files/win11/fix_check.ppm'], capture_output=True, timeout=15).stdout
sys.path.insert(0, r'C:\Users\33043\OneDrive\Desktop\临时\hqodroid\AuroraVM-fork\tests\aurorajit')
from check_winpe import png
from pathlib import Path
out = Path(r'C:\Users\33043\OneDrive\Desktop\临时\hqodroid\AuroraVM-fork\build\windows') / 'fix_check.png'
out.write_bytes(png(raw)); print('saved', out, len(raw))
