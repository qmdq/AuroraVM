import subprocess, sys, time, json
s = '461QNFD3XD43Q'
p = 'com.pxkf.qodroid.aurorajit'
adb = ['adb', '-s', s]

def qmp(op, **kw):
    d = json.dumps({'execute': op, 'arguments': kw}) + '\n'
    return subprocess.run(adb + ['shell','-T',
        'run-as ' + p + ' sh -c ' + repr('nc -w 5 -U files/qmp.sock')],
        input=d.encode(), capture_output=True, timeout=15).stdout

def key(q, chord=None, hold=60):
    ks = [{'type':'qcode','data':x} for x in (chord or [q])]
    qmp('send-key', keys=ks, **{'hold-time': hold})
    time.sleep(0.05)

def text(t):
    for ch in t:
        if ch == ' ': key('spc')
        elif ch == '-': key('minus')
        elif ch == '.': key('dot')
        elif ch == '\\': key('backslash')
        elif ch == '/': key('slash')
        elif ch == ':': key('semicolon', ['shift','semicolon'])
        elif ch == '"': key('apostrophe', ['shift','apostrophe'])
        elif ch == '=': key('equal')
        elif ch.isupper(): key(ch.lower(), ['shift', ch.lower()])
        else: key(ch)

# Shift+F10 to open cmd during OOBE/Setup
key('f10', ['shift', 'f10'], hold=80)
time.sleep(2)
# Clear all setup status flags
text('reg delete HKLM\\SYSTEM\\Setup\\Status /v AuditBoot /f')
key('ret')
time.sleep(1)
text('reg add HKLM\\SYSTEM\\Setup\\Status /v AuditBoot /t REG_DWORD /d 0 /f')
key('ret')
time.sleep(1)
text('reg add HKLM\\SYSTEM\\Setup\\Status /v SysprepStatus /t REG_DWORD /d 0 /f')
key('ret')
time.sleep(1)
text('shutdown /r /t 0')
key('ret')
time.sleep(5)
# Screendump to verify
time.sleep(20)
qmp('screendump', filename='win11/fix1.ppm')
print('done', flush=True)
