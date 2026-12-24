import subprocess, time, sys
s = '461QNFD3XD43Q'
p = 'com.pxkf.qodroid.aurorajit'
time.sleep(int(sys.argv[1]) if len(sys.argv) > 1 else 30)
data = b'{"execute":"qmp_capabilities"}\n{"execute":"screendump","arguments":{"filename":"files/win11/now.ppm"}}\n'
r = subprocess.run(['adb','-s',s,'shell','-T',
    'run-as ' + p + ' sh -c ' + repr('nc -w 5 -U files/qmp.sock')],
    input=data, capture_output=True, timeout=15)
print(r.stdout.decode()[-300:])
r = subprocess.run(['adb','-s',s,'shell','-T',
    'run-as ' + p + ' ls -la files/win11/now.ppm'], capture_output=True, timeout=10)
print(r.stdout.decode())
