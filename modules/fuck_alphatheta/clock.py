import sys
import time
import threading
import rtmidi
from typing import Optional

class MidiClockGenerator:
    """ Generates MIDI clock given a BPM value. """
    @staticmethod
    def list_ports():
        """ Prints available MIDI output and input ports to stdout. """
        midiout = rtmidi.MidiOut()
        out_ports = midiout.get_ports()
        print("Available MIDI OUTPUT ports:")
        if not out_ports:
            print("  None")
        else:
            for idx, port_name in enumerate(out_ports):
                print(f"  [{idx}] {port_name}")
                
        print("\nAvailable MIDI INPUT ports:")
        midiin = rtmidi.MidiIn()
        in_ports = midiin.get_ports()
        if not in_ports:
            print("  None")
        else:
            for idx, port_name in enumerate(in_ports):
                print(f"  [{idx}] {port_name}")

    def __init__(self, port_name="Fuck Alphatheta Clock", target_port: Optional[str] = None):
        self.bpm = 0.0
        self.interval = 0.0
        self.running = False
        self.thread: Optional[threading.Thread] = None
        
        self.midiout = rtmidi.MidiOut()
        available_ports = self.midiout.get_ports()
        
        try:
            # Note: For Windows, this typically fails unless using special third-party drivers.
            self.midiout.open_virtual_port(port_name)
            print(f"Opened virtual MIDI port: {port_name}", file=sys.stderr)
        except (rtmidi.SystemError, NotImplementedError, rtmidi.InvalidPortError, rtmidi.InvalidUseError) as e:
            if available_ports:
                resolved = False
                
                if target_port is not None:
                    # User explicitly requested a specific hardware/loop port by name or index
                    try:
                        idx = int(target_port)
                        if 0 <= idx < len(available_ports):
                            self.midiout.open_port(idx)
                            print(f"Opened MIDI port [{idx}]: {available_ports[idx]}", file=sys.stderr)
                            resolved = True
                    except ValueError:
                        for idx, port in enumerate(available_ports):
                            if target_port.lower() in port.lower():
                                self.midiout.open_port(idx)
                                print(f"Opened MIDI port: {port}", file=sys.stderr)
                                resolved = True
                                break
                    if not resolved:
                        print(f"Warning: Could not find requested port '{target_port}'.", file=sys.stderr)
                
                # Default automatic resolution logic if no explicit port worked
                if not resolved:
                    for idx, port in enumerate(available_ports):
                        if "loopMIDI" in port or "virtual" in port.lower():
                            self.midiout.open_port(idx)
                            print(f"Opened fallback MIDI port: {port}", file=sys.stderr)
                            break
                    else:
                        self.midiout.open_port(0)
                        print(f"Opened fallback MIDI port: {available_ports[0]}", file=sys.stderr)
            else:
                print("Warning: No MIDI ports available to open.", file=sys.stderr)

    def set_bpm(self, bpm: float):
        if bpm <= 0:
            if self.bpm > 0:
                try:
                    self.midiout.send_message([0xFC]) # Stop
                except Exception:
                    pass
            self.bpm = 0
            self.interval = 0
        else:
            if self.bpm <= 0:
                try:
                    self.midiout.send_message([0xFA]) # Start
                except Exception:
                    pass
            self.bpm = bpm
            self.interval = 60.0 / (bpm * 24.0)
            
    def _clock_loop(self):
        clock_msg = [0xF8]
        while self.running:
            if self.bpm > 0 and self.interval > 0:
                start_time = time.perf_counter()
                
                self.midiout.send_message(clock_msg)
                target_time = start_time + self.interval
                
                while True:
                    now = time.perf_counter()
                    if now >= target_time:
                        break
                    
                    time_left = target_time - now
                    if time_left > 0.002:
                        time.sleep(0.001)
            else:
                time.sleep(0.1)

    def start(self):
        if not self.running:
            self.running = True
            self.thread = threading.Thread(target=self._clock_loop, daemon=True)
            self.thread.start()

    def reset_clock(self):
        """ Resets the sequence by quickly firing Stop and Start messages. """
        if self.bpm > 0 and self.running:
            try:
                self.midiout.send_message([0xFC]) # Stop
                self.midiout.send_message([0xFA]) # Start
                print("MIDI Clock explicitly reset (0xFC -> 0xFA)", file=sys.stderr)
            except Exception:
                pass

    def stop(self):
        self.running = False
        if self.thread:
            self.thread.join(timeout=1.0)
        
        try:
            self.midiout.send_message([0xFC])
        except Exception:
            pass
        
        del self.midiout
