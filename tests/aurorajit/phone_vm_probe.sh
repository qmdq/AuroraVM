#!/system/bin/sh
# Read-only snapshot of the running VM's host side: thermal caps, frequencies,
# swap and page-fault rate of the QEMU process, per-thread scheduler wait.
# Usage: adb push tests/aurorajit/phone_vm_probe.sh /data/local/tmp/ && adb shell sh /data/local/tmp/phone_vm_probe.sh
pid=$(pidof libqemu-system-aarch64.so)
echo "---temp (C)---"
for z in /sys/class/thermal/thermal_zone*; do
    t=$(cat "$z/type")
    case "$t" in cpu-*|skin*|quiet*) echo "$t $(( $(cat "$z/temp") / 1000 ))";; esac
done
echo "---freq kHz (cur max cpuinfo_max gov)---"
for p in /sys/devices/system/cpu/cpufreq/policy*; do
    echo "$p $(cat "$p/scaling_cur_freq") $(cat "$p/scaling_max_freq") $(cat "$p/cpuinfo_max_freq") $(cat "$p/scaling_governor")"
done
echo "---mem---"
head -3 /proc/meminfo
cat /proc/pressure/memory
grep -E "VmRSS|VmSwap|Threads" "/proc/$pid/status"
echo "---faults over 10 s---"
ma=$(awk '{print $12}' "/proc/$pid/stat")
mi=$(awk '{print $10}' "/proc/$pid/stat")
snap() {
    for t in "/proc/$pid/task"/*; do
        [ -r "$t/stat" ] || continue
        set -- $(sed 's/.*) //' "$t/stat")
        echo "${t##*/}|$(cat "$t/comm")|run=$((${12} + ${13}))|$(awk '{print $2}' "$t/schedstat")"
    done
}
snap > /data/local/tmp/vmprobe1.txt
sleep 10
snap > /data/local/tmp/vmprobe2.txt
mb=$(awk '{print $12}' "/proc/$pid/stat")
mib=$(awk '{print $10}' "/proc/$pid/stat")
echo "majflt/s=$(( (mb - ma) / 10 )) minflt/s=$(( (mib - mi) / 10 ))"
echo "---threads: run over 10 s (10 ms units), runqueue wait ms, name---"
while IFS='|' read tid n1 r1 w1; do
    l2=$(grep "^$tid|" /data/local/tmp/vmprobe2.txt)
    [ -n "$l2" ] || continue
    IFS='|' read _ _ r2 w2 <<EOF
$l2
EOF
    echo "$(( (${r2#run=} - ${r1#run=}) / 100 )) $tid wait=$(( (${w2} - ${w1}) / 1000000 ))ms $n1"
done < /data/local/tmp/vmprobe1.txt | sort -rn | head -12
rm -f /data/local/tmp/vmprobe1.txt /data/local/tmp/vmprobe2.txt
