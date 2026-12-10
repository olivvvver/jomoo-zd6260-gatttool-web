#!/usr/bin/env python3
"""九牧 ZD6260 控制工具（gatttool 通道，绕过 BlueZ/bleak）

为什么不用 jomoo_probe.py / bleak：
    本机 USB 蓝牙是 CSR 4.0 仿制芯片（0a12:0001，HCI ver 6 rev 22bb）。
    BlueZ 5.72 的 LE accept-list 路径在这颗芯片上失效，`Device1.Connect()`
    会静默超时（btmon 里连 LE Create Connection 指令都不发）。
    裸 HCI 的 gatttool 通道不受影响，可以正常连、正常收发。

用法（需要 root，因为 gatttool 要开原始 HCI socket）：
    sudo python3 jomoo_gatt.py read                    # 只读状态
    sudo python3 jomoo_gatt.py action small_flush      # 读状态后下发动作
    sudo python3 jomoo_gatt.py action stop
    sudo python3 jomoo_gatt.py send f3f4089200e2000000007cfc   # 发原始帧

参数：
    -b / --address   蓝牙 MAC（必填，或用环境变量 JOMOO_ADDR）
    -t / --timeout   连接后等待回帧秒数，默认 4

注意：
    * 马桶 BLE 同时只允许一个中心设备；用手机小程序前先退出。
    * 动作帧携带全量参数，本脚本会先读一次状态再构造，读不到状态就拒绝下发。
    * 涉及水/电，冲水/翻盖/清洗类动作第一次用请人在旁边。
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from jomoo_probe import (  # noqa: E402
    ACTION_NAMES, build_action, build_frame, fmt_state, is_valid,
    parse_state, QUERY_FILTER, QUERY_STATE,
)

DEFAULT_ADDR = os.environ.get("JOMOO_ADDR", "")
HANDLE_FFE1 = "0x0013"      # FFE1 value handle
HANDLE_CCCD = "0x0014"      # FFE1 的 CCCD
NOTIFY_RE = re.compile(r"Notification handle = 0x0013 value: ([0-9a-f ]+)")


def _need_root() -> None:
    if os.geteuid() != 0:
        sys.exit("需要 root 权限（gatttool 要开原始 HCI socket）：\n"
                 f"  sudo {sys.executable} {os.path.abspath(__file__)} " + " ".join(sys.argv[1:]))


def _gatttool(script: list[tuple[float, str]], address: str, total: float) -> str:
    """把 (等待秒数, 命令) 序列喂给 gatttool 交互模式，返回全部输出."""
    if not shutil.which("gatttool"):
        sys.exit("找不到 gatttool，请先装：sudo apt install -y bluez-deprecated-tools")

    # gatttool 交互模式是逐行读的，用 shell 侧 sleep 控制节奏更可靠
    lines = [f"echo {cmd!r}; sleep {wait}" for wait, cmd in script]
    cmdline = "; ".join(lines)
    full = f"({cmdline}) | timeout {int(total)} gatttool -b {address} -I"
    proc = subprocess.run(["bash", "-c", full], capture_output=True, text=True, timeout=total + 10)
    return proc.stdout + proc.stderr


def _extract_frames(out: str) -> list[bytes]:
    frames, seen = [], set()
    for h in NOTIFY_RE.findall(out):
        b = bytes.fromhex(h.replace(" ", "").strip())
        if b.hex() not in seen:
            seen.add(b.hex())
            frames.append(b)
    return frames


def _check_connected(out: str) -> None:
    if "Connection successful" in out:
        return
    m = re.search(r"Error:.*", out)
    hint = m.group(0) if m else "未知原因"
    sys.exit(f"连接失败：{hint}\n"
             "可尝试重置适配器后再来：sudo hciconfig hci0 down && sleep 1 && sudo hciconfig hci0 up")


def do_read(address: str, wait: float) -> tuple[list[bytes], dict]:
    script = [
        (4, "connect"),
        (1, f"char-write-req {HANDLE_CCCD} 0100"),
        (1, f"char-write-cmd {HANDLE_FFE1} {QUERY_STATE.hex()}"),
        (0.4, f"char-write-cmd {HANDLE_FFE1} {QUERY_FILTER.hex()}"),
        (wait, "exit"),
    ]
    out = _gatttool(script, address, total=wait + 15)
    _check_connected(out)
    frames = _extract_frames(out)
    return frames, parse_state(frames)


def do_action(address: str, name: str, wait: float) -> None:
    print(f"① 读取状态快照（{name} 需要全量参数）…")
    frames, state = do_read(address, wait=3)
    if not frames:
        sys.exit("没读到任何回帧，为安全起见不下发动作")
    if "FA" not in (state.get("_seen") or set()) and "E2" not in (state.get("_seen") or set()):
        sys.exit("没拿到参数快照（FA/E2），为安全起见不下发动作")
    print(f"   收到 {len(frames)} 帧，当前：工作状态={state.get('work_mode')} 座温={state.get('seat_temp')}")

    order = ACTION_NAMES[name]
    frame = build_action(state, order)
    print(f"② 下发 {name} (0x{order:02X})：{frame.hex()}")

    script = [
        (4, "connect"),
        (1, f"char-write-req {HANDLE_CCCD} 0100"),
        (1, f"char-write-cmd {HANDLE_FFE1} {frame.hex()}"),
        (wait, "exit"),
    ]
    out = _gatttool(script, address, total=wait + 15)
    _check_connected(out)
    got = _extract_frames(out)
    print(f"③ 回传 {len(got)} 帧：")
    for f in got:
        print(f"   {f.hex()}  cmd={f[5]:02X} src={f[3]:02X} "
              f"{'校验OK' if is_valid(f) else '校验FAIL'}")
    if any(f[5] == order and f[3] == 0x21 and f[4] == 0x92 for f in got):
        print("   ↑ 含设备回显帧（src=21 dst=92），指令已被接受")
    st = parse_state(got)
    if "FA" in (st.get("_seen") or set()):
        print(f"\n动作后状态：工作状态={st.get('work_mode')} 冲水中={bool(st.get('flush_small') or st.get('flush_large'))}")


def do_send(address: str, hex_frame: str, wait: float) -> None:
    frame = bytes.fromhex(hex_frame.replace(" ", ""))
    if not is_valid(frame):
        print("警告：该帧校验不通过，仍会发送")
    script = [
        (4, "connect"),
        (1, f"char-write-req {HANDLE_CCCD} 0100"),
        (1, f"char-write-cmd {HANDLE_FFE1} {frame.hex()}"),
        (wait, "exit"),
    ]
    out = _gatttool(script, address, total=wait + 15)
    _check_connected(out)
    print(f"已发送 {frame.hex()}，回传 {len(_extract_frames(out))} 帧")


def main() -> None:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-b", "--address", default=argparse.SUPPRESS,
                        help=f"蓝牙 MAC，默认 {DEFAULT_ADDR}")
    common.add_argument("-t", "--timeout", type=float, default=argparse.SUPPRESS,
                        help="连接后等待回帧秒数，默认 4")

    ap = argparse.ArgumentParser(description="九牧 ZD6260 控制工具（gatttool 通道）",
                                 parents=[common])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("read", parents=[common], help="只读状态")
    p = sub.add_parser("action", parents=[common], help="读状态后下发动作")
    p.add_argument("name", choices=sorted(ACTION_NAMES))
    p = sub.add_parser("send", parents=[common], help="发送原始十六进制帧")
    p.add_argument("frame")
    args = ap.parse_args()

    address = getattr(args, "address", DEFAULT_ADDR)
    timeout = getattr(args, "timeout", 4.0)

    if not address:
        sys.exit("缺少马桶 BLE MAC 地址。请用 -b 指定，或设置 JOMOO_ADDR 环境变量。")

    _need_root()

    if args.cmd == "read":
        frames, state = do_read(address, timeout)
        print(f"共 {len(frames)} 帧：")
        for f in frames:
            print(f"  {f.hex()}  {len(f)}B  cmd={f[5]:02X}  "
                  f"{'校验OK' if is_valid(f) else '校验FAIL'}")
        print()
        print(fmt_state(state))
    elif args.cmd == "action":
        do_action(address, args.name, timeout)
    else:
        do_send(address, args.frame, timeout)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
