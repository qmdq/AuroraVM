import subprocess, time, json
s = '461QNFD3XD43Q'
p = 'com.pxkf.qodroid.aurorajit'
adb = ['adb', '-s', s]
def qmp(op, **kw):
    d = json.dumps({'execute': op, 'arguments': kw}) + '\n'
    return subprocess.run(adb + ['shell','-T',
        'run-as ' + p + ' sh -c ' + repr('nc -w 5 -U files/qmp.sock')],
        input=d.encode(), capture_output=True, timeout=15).stdout
# Click OK button at approximately (806, 419)
x = int(806 * 32767 / 1280); y = int(419 * 32767 / 720)
qmp('input-send-event', events=[
    {'type':'abs','data':{'axis':'x','value':x}},
    {'type':'abs','data':{'axis':'y','value':y}}])
time.sleep(0.2)
qmp('input-send-event', events=[{'type':'btn','data':{'down':True,'button':'left'}}])
time.sleep(0.15)
qmp('input-send-event', events=[{'type':'btn','data':{'down':False,'button':'left'}}])
print('clicked OK', flush=True)
# Wait for reboot and boot to complete
time.sleep(120)
# Screendump
qmp('screendump', filename='win11/after_ok.ppm')
print('done', flush=True)
