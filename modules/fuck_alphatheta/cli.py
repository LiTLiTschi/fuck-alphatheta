import sys
import time
import argparse
import os
import rtmidi
import yaml
from .clock import MidiClockGenerator

CONFIG_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "config",
    "clock_config.yaml",
)

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def note_name(num: int) -> str:
    return f"{NOTE_NAMES[num % 12]}{(num // 12) - 1}"


def hex_bytes(message) -> str:
    return " ".join(f"{b:02X}" for b in message)


def describe_message(message):
    """Return (type, channel_1based, data1, data2, human_description)."""
    if not message:
        return None
    status = message[0]
    if status < 0x80:
        return None
    # SysEx: full message from F0..F7
    if status == 0xF0:
        return ("sysex", None, None, None,
                f"SysEx ({len(message)} bytes): {hex_bytes(message)}")
    # Other system messages (0xF1..0xFF)
    if status >= 0xF0:
        return ("system", None, message[1] if len(message) > 1 else None,
                message[2] if len(message) > 2 else None,
                f"System message status={hex(status)}")
    kind = status & 0xF0
    ch = (status & 0x0F) + 1
    d1 = message[1] if len(message) > 1 else 0
    d2 = message[2] if len(message) > 2 else None
    if kind == 0x80:
        return ("note_off", ch, d1, d2, f"Note Off {note_name(d1)} ch{ch}")
    if kind == 0x90:
        label = "Note On" if (d2 or 0) > 0 else "Note On (vel=0)"
        return ("note_on", ch, d1, d2, f"{label} {note_name(d1)} ch{ch} vel={d2}")
    if kind == 0xA0:
        return ("aftertouch", ch, d1, d2, f"Aftertouch {note_name(d1)} ch{ch} val={d2}")
    if kind == 0xB0:
        return ("cc", ch, d1, d2, f"CC {d1} ch{ch} val={d2}")
    if kind == 0xC0:
        return ("pc", ch, d1, None, f"Program Change {d1} ch{ch}")
    if kind == 0xD0:
        return ("channel_pressure", ch, d1, None, f"Channel Pressure ch{ch} val={d1}")
    if kind == 0xE0:
        bend = (d1 | ((d2 or 0) << 7)) - 8192
        return ("pitch_bend", ch, d1, d2, f"Pitch Bend ch{ch} val={bend}")
    return ("other", ch, d1, d2, f"Unknown status={hex(status)}")


def load_config() -> dict:
    if not os.path.exists(CONFIG_FILE):
        return {}
    with open(CONFIG_FILE, "r") as f:
        return yaml.safe_load(f) or {}


def save_config(config: dict) -> None:
    os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
    with open(CONFIG_FILE, "w") as f:
        yaml.dump(config, f, sort_keys=False)


def show_config(config: dict) -> None:
    if not config:
        print("(no configuration saved yet)")
        return
    print("Current clock configuration:")
    print(f"  config file   : {CONFIG_FILE}")
    print(f"  output_port   : {config.get('output_port', '(unset)')}")
    print(f"  reset_port    : {config.get('reset_port', '(unset)')}")
    rm = config.get("reset_message")
    if rm:
        print("  reset_message :")
        print(f"      description : {rm.get('description', '(none)')}")
        print(f"      type        : {rm.get('type')}")
        if rm.get("type") == "sysex":
            bts = rm.get("bytes", [])
            print(f"      bytes       : {' '.join(f'{b:02X}' for b in bts)}")
            print(f"      match_length: {rm.get('match_length', len(bts))}")
        else:
            print(f"      channel     : {rm.get('channel')}")
            print(f"      data1       : {rm.get('data1')}")
            if rm.get("match_data2") is not None:
                print(f"      match_data2 : {rm.get('match_data2')}")
    else:
        print("  reset_message : (unset)")


def resolve_port(port_name_or_idx: str, ports: list) -> int:
    """Return an index into ports for the given substring or numeric index, or -1."""
    if port_name_or_idx is None or port_name_or_idx == "":
        return -1
    try:
        idx = int(port_name_or_idx)
        if 0 <= idx < len(ports):
            return idx
        return -1
    except ValueError:
        pass
    for i, p in enumerate(ports):
        if port_name_or_idx.lower() in p.lower():
            return i
    return -1


def prompt_port(label: str, ports: list, current: str) -> str:
    if not ports:
        print(f"  (no {label} ports detected)")
        return current
    print(f"\nAvailable {label} ports:")
    for i, p in enumerate(ports):
        marker = "  "
        if current and resolve_port(current, ports) == i:
            marker = "* "
        print(f"{marker}[{i}] {p}")
    shown = current if current else "(none)"
    choice = input(
        f"Select {label} port by index or substring "
        f"[current: {shown}, enter to keep, '-' to clear]: "
    ).strip()
    if choice == "":
        return current
    if choice == "-":
        return ""
    return choice


def learn_reset_message(port_idx: int, port_name: str, timeout_s: float = 30.0):
    """Listen on the given MIDI input port and capture a single trigger message."""
    midiin = rtmidi.MidiIn()
    midiin.open_port(port_idx)
    midiin.ignore_types(sysex=False, timing=True, active_sense=True)
    print(f"\nListening on [{port_idx}] {port_name}")
    print("Press the button/pad/key on your controller to capture the reset trigger.")
    print(f"(Timeout: {int(timeout_s)}s. Press Ctrl+C to cancel. SysEx is supported.)")

    captured_message = None
    captured_decoded = None
    deadline = time.time() + timeout_s
    try:
        while time.time() < deadline:
            msg = midiin.get_message()
            if msg:
                message, _ = msg
                decoded = describe_message(message)
                if not decoded:
                    continue
                mtype, ch, d1, d2, desc = decoded
                if mtype == "note_off":
                    continue
                if mtype == "note_on" and (d2 or 0) == 0:
                    continue
                print(f"  received: {desc}")
                captured_message = list(message)
                captured_decoded = decoded
                break
            time.sleep(0.005)
    except KeyboardInterrupt:
        print("\nCancelled.")
        del midiin
        return None

    del midiin
    if not captured_decoded:
        print("Timed out without receiving a message.")
        return None

    mtype, ch, d1, d2, desc = captured_decoded
    if mtype == "sysex":
        total = len(captured_message)
        entry = {
            "type": "sysex",
            "bytes": captured_message,
            "match_length": total,
            "description": desc,
        }
        print(f"Captured SysEx ({total} bytes): {hex_bytes(captured_message)}")
        print("If the last bytes toggle (e.g. button on/off pairs), lower the match length")
        print("so only the leading prefix is compared.")
        ans = input(f"Match length in bytes [default {total}]: ").strip()
        if ans:
            try:
                ml = int(ans)
                if 1 <= ml <= total:
                    entry["match_length"] = ml
                    entry["description"] = (
                        f"SysEx prefix ({ml}/{total} bytes): "
                        f"{hex_bytes(captured_message[:ml])}"
                    )
                else:
                    print(f"Invalid length; keeping {total}.")
            except ValueError:
                print(f"Invalid number; keeping {total}.")
    else:
        entry = {
            "type": mtype,
            "channel": ch,
            "data1": d1,
            "description": desc,
            "match_data2": None,
        }
        if mtype == "cc":
            ans = input(
                f"Match only when CC value == {d2}? (y/N, default: match any non-zero): "
            ).strip().lower()
            if ans == "y":
                entry["match_data2"] = d2

    confirm = input(f"Save this trigger? [{entry['description']}] (Y/n): ").strip().lower()
    if confirm == "n":
        return None
    return entry


def run_setup():
    config = load_config()
    print("\n=== MIDI Clock Setup ===")
    show_config(config)

    out_ports = rtmidi.MidiOut().get_ports()
    in_ports = rtmidi.MidiIn().get_ports()

    config["output_port"] = prompt_port("OUTPUT", out_ports, config.get("output_port", ""))
    config["reset_port"] = prompt_port("INPUT (reset trigger)", in_ports, config.get("reset_port", ""))

    if config.get("reset_port"):
        in_idx = resolve_port(config["reset_port"], in_ports)
        if in_idx < 0:
            print(f"Warning: reset_port '{config['reset_port']}' not found among current input ports.")
            print("Skipping MIDI learn. You can re-run --setup after connecting the device.")
        else:
            ans = input("\nLearn the MIDI reset message now? (Y/n): ").strip().lower()
            if ans != "n":
                entry = learn_reset_message(in_idx, in_ports[in_idx])
                if entry:
                    config["reset_message"] = entry
                    print(f"Captured: {entry['description']}")
                else:
                    print("No reset message captured; keeping previous value if any.")

    save_config(config)
    print(f"\nConfiguration saved to {CONFIG_FILE}\n")
    show_config(config)


def matches_reset(message, cfg: dict) -> bool:
    decoded = describe_message(message)
    if not decoded:
        return False
    mtype, ch, d1, d2, _ = decoded
    if mtype != cfg.get("type"):
        return False
    if mtype == "sysex":
        expected = list(cfg.get("bytes", []))
        if not expected:
            return False
        ml = cfg.get("match_length") or len(expected)
        if len(message) < ml or len(expected) < ml:
            return False
        return list(message[:ml]) == expected[:ml]
    if cfg.get("channel") is not None and ch != cfg.get("channel"):
        return False
    if cfg.get("data1") is not None and d1 != cfg.get("data1"):
        return False
    if mtype == "note_on" and (d2 or 0) == 0:
        return False
    match_d2 = cfg.get("match_data2")
    if match_d2 is not None and d2 != match_d2:
        return False
    if mtype == "cc" and match_d2 is None and (d2 or 0) == 0:
        return False
    return True


def setup_reset_listener(clock, port_name_or_idx, reset_message_cfg=None):
    midiin = rtmidi.MidiIn()
    ports = midiin.get_ports()
    if not ports:
        print("Warning: No MIDI input ports available for reset listener.", file=sys.stderr)
        return None

    idx = resolve_port(port_name_or_idx, ports)
    if idx < 0:
        print(f"Warning: Could not open reset input port '{port_name_or_idx}'.", file=sys.stderr)
        return None

    midiin.open_port(idx)
    midiin.ignore_types(sysex=False, timing=True, active_sense=True)
    if reset_message_cfg:
        print(
            f"Listening for Reset on MIDI IN [{idx}] {ports[idx]} :: "
            f"{reset_message_cfg.get('description', reset_message_cfg)}",
            file=sys.stderr,
        )
    else:
        print(
            f"Listening for Reset on MIDI IN [{idx}] {ports[idx]} :: any Note-On",
            file=sys.stderr,
        )

    def midi_callback(event, data=None):
        message, _ = event
        if reset_message_cfg:
            if matches_reset(message, reset_message_cfg):
                clock.reset_clock()
            return
        if len(message) >= 3 and (message[0] & 0xF0) == 0x90 and message[2] > 0:
            clock.reset_clock()

    midiin.set_callback(midi_callback)
    return midiin


def clock_main():
    """Entry point for the BPM-to-MIDI clock functionality."""
    parser = argparse.ArgumentParser(description="Read BPM from stdin and generate MIDI clock.")
    parser.add_argument("-p", "--port", dest="target_port", type=str, default=None,
                        help="Target MIDI OUTPUT port (name substring or index).")
    parser.add_argument("-l", "--list-ports", action="store_true",
                        help="List all available MIDI ports and exit.")
    parser.add_argument("-k", "--keep-alive", action="store_true",
                        help="Keep running the clock even after the stdin stream closes.")
    parser.add_argument("-r", "--reset-port", type=str, default=None,
                        help="MIDI INPUT port to listen on for reset triggers.")
    parser.add_argument("--setup", action="store_true",
                        help="Run interactive setup (ports + MIDI-learn reset message).")
    parser.add_argument("--show-config", action="store_true",
                        help="Print the currently saved configuration and exit.")
    parser.add_argument("--clear-reset", action="store_true",
                        help="Clear the stored reset_message from the config and exit.")
    args = parser.parse_args()

    if args.show_config:
        show_config(load_config())
        sys.exit(0)

    if args.clear_reset:
        cfg = load_config()
        cfg.pop("reset_message", None)
        save_config(cfg)
        print("Cleared reset_message from config.")
        sys.exit(0)

    if args.setup:
        run_setup()
        sys.exit(0)

    if args.list_ports:
        MidiClockGenerator.list_ports()
        sys.exit(0)

    config = load_config()
    target_port = args.target_port if args.target_port else config.get("output_port")
    reset_port = args.reset_port if args.reset_port else config.get("reset_port")
    reset_msg_cfg = config.get("reset_message")

    clock = MidiClockGenerator(target_port=target_port)
    clock.start()

    midi_in_ref = None
    if reset_port:
        midi_in_ref = setup_reset_listener(clock, reset_port, reset_msg_cfg)

    print("MIDI Clock Generator running. Send BPM values via stdin (e.g., '120').", file=sys.stderr)

    try:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            if line.upper() == "RESET":
                clock.reset_clock()
                continue
            try:
                bpm = float(line)
                clock.set_bpm(bpm)
                print(f"Updated BPM to: {bpm}", file=sys.stderr)
            except ValueError:
                print(f"Ignored invalid BPM input: {line}", file=sys.stderr)

        if args.keep_alive and clock.bpm > 0:
            print("Input stream closed. Keeping clock alive... (Ctrl+C to stop)", file=sys.stderr)
            while True:
                time.sleep(1)
    except KeyboardInterrupt:
        print("Stopping MIDI Clock Generator...", file=sys.stderr)
    finally:
        clock.stop()
        if midi_in_ref is not None:
            del midi_in_ref


if __name__ == "__main__":
    clock_main()
