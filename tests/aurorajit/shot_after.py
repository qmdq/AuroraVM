import subprocess, sys, json, time
s = '461QNFD3XD43Q'
p = 'com.pxkf.qodroid.aurorajit'
adb = ['adb', '-s', s]
d = b'{\"execute\":\"qmp_capabilities\"}\n{\"execute\":\"screendump\",\"arguments\":{\"filename\":\"win11/after_ok.ppm\"}}\n'
r = subprocess.run(adb + ['shell','-T',
    'run-as ' + p + ' sh -c ' + repr('nc -w 5 -U files/qmp.sock')],
    input=d, capture_output=True, timeout=15)
print(r.stdout.decode()[-100:])
raw = subprocess.run(adb + ['exec-out',
    'run-as ' + p + ' cat files/win11/after_ok.ppm'], capture_output=True, timeout=15).stdout
sys.path.insert(0, r'C:\Users\33043\OneDrive\Desktop\临时\hqodroid\AuroraVM-fork\tests\aurorajit')
from check_winpe import png
from pathlib import Path
out = Path(r'C:\Users\33043\OneDrive\Desktop\临时\hqodroid\AuroraVM-fork\build\windows') / 'after_ok.png'
out.write_bytes(png(raw)); print('saved', out, len(raw))
