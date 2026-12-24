import subprocess, time, json
s = '461QNFD3XD43Q'
p = 'com.pxkf.qodroid.aurorajit'
adb = ['adb', '-s', s]
def qmp(op, **kw):
    d = json.dumps({'execute': op, 'arguments': kw}) + '\n'
    return subprocess.run(adb + ['shell','-T',
        'run-as ' + p + ' sh -c ' + repr('nc -w 5 -U files/qmp.sock')],
        input=d.encode(), capture_output=True, timeout=15).stdout
def key(q, chord=None, hold=80):
    ks = [{'type':'qcode','data':x} for x in (chord or [q])]
    qmp('send-key', keys=ks, **{'hold-time': hold})
    time.sleep(0.08)
def text(t):
    for ch in t:
        if ch == ' ': key('spc')
        elif ch == '\\': key('backslash')
        elif ch == '/': key('slash')
        elif ch == '-': key('minus')
        elif ch == '_': key('underscore', ['shift','minus'])
        elif ch == ':': key('semicolon', ['shift','semicolon'])
        elif ch == '"': key('apostrophe', ['shift','apostrophe'])
        elif ch == '=': key('equal')
        elif ch.isupper(): key(ch.lower(), ['shift', ch.lower()])
        else: key(ch)
# Send Shift+F10 to open command prompt (even with dialog showing)
key('f10', ['shift', 'f10'], hold=100)
time.sleep(3)
# Screenshot to verify cmd opened
qmp('screendump', filename='win11/fix2_cmd.ppm')
print('cmd sent, screenshot taken', flush=True)
# If cmd opened behind dialog, try clicking on the cmd window area first
x = int(640 * 32767 / 1280); y = int(500 * 32767 / 720)
qmp('input-send-event', events=[
    {'type':'abs','data':{'axis':'x','value':x}},
    {'type':'abs','data':{'axis':'y','value':y}}])
time.sleep(0.3)
qmp('input-send-event', events=[{'type':'btn','data':{'down':True,'button':'left'}}])
time.sleep(0.15)
qmp('input-send-event', events=[{'type':'btn','data':{'down':False,'button':'left'}}])
time.sleep(1)
# Type the critical registry fix: delete entire Setup\Status key
text('reg delete HKLM')
key('backslash')
text('SYSTEM')
key('backslash')
text('Setup')
key('backslash')
text('Status /f')
key('ret')
time.sleep(2)
# Reboot
text('shutdown /r /t 0')
key('ret')
time.sleep(5)
# Wait for reboot then screendump
time.sleep(120)
qmp('screendump', filename='win11/fix2_after.ppm')
print('done', flush=True)
