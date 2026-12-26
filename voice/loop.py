"""Wires the whole voice pipeline together as a state machine:

  IDLE  -- "jarvis" heard --> PIN PROMPT
  PIN PROMPT -- correct --> ACTIVE
  PIN PROMPT -- wrong/closed --> IDLE  (try "jarvis" again)
  ACTIVE -- normal speech --> agent -> spoken reply -> stays ACTIVE
  ACTIVE -- "bye jarvis" heard in transcript --> program exits entirely

Two different mic configurations are used because the two engines expect
different chunk sizes: openWakeWord wants 1280-sample chunks (80ms),
webrtcvad wants 480-sample chunks (30ms) — see wake_word.py / vad.py.
Rather than force one chunk size on both, the input stream is closed and
reopened at the right size when switching between IDLE and ACTIVE.

Honest caveat: like the original version of this file, this can't be
verified without real hardware (mic, speakers, and now also a display
for the PIN popup) — everything here is written to each library's
actually-checked API, but expect to tune WAKE_THRESHOLD (wake_word.py)
and SILENCE_FRAMES_TO_END_UTTERANCE below against your own setup.
"""

import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import sounddevice as sd

from config import settings
from core.agent import agent
from core.approval import ask_in_popup
from core.pin_lock import prompt_for_pin
from core.runner import ask_jarvis, friendly_error
from core.turn import Channel, Principal
from voice.audio_utils import frames_to_wav_bytes, play_pcm
from voice.stt import transcribe
from voice.tts import SAMPLE_RATE as TTS_SAMPLE_RATE
from voice.tts import synthesize_speech
from voice.vad import VoiceActivityDetector
from voice.wake_word import CHUNK_SIZE as WAKE_CHUNK_SIZE
from voice.wake_word import SAMPLE_RATE as WAKE_SAMPLE_RATE
from voice.wake_word import detect_wake_word

SILENCE_FRAMES_TO_END_UTTERANCE = 20  # tune against your mic/room
EXIT_PHRASE = "bye jarvis"
THREAD_ID = "voice-loop"
MAX_UTTERANCE_SECONDS = 60
MAX_PIN_ATTEMPTS = 5
PIN_LOCKOUT_SECONDS = 300

logger = logging.getLogger("voice")


def _show(line: str) -> None:
    """Prints the conversation in a terminal, but keeps it out of service logs."""
    if sys.stdout.isatty():
        print(line)


def _wait_for_wake_word() -> None:
    """Blocks until "jarvis" is heard. Cheap and local — no STT or LLM
    calls happen out here, so idling costs nothing but CPU."""
    print("Jarvis is idle — say 'jarvis' to start.")
    stream = sd.InputStream(
        samplerate=WAKE_SAMPLE_RATE, channels=1, dtype="int16", blocksize=WAKE_CHUNK_SIZE
    )
    stream.start()
    try:
        while True:
            frame, _ = stream.read(WAKE_CHUNK_SIZE)
            if detect_wake_word(frame.flatten().tolist()):
                return
    finally:
        stream.stop()
        stream.close()


def _speak(text: str) -> None:
    play_pcm(synthesize_speech(text), TTS_SAMPLE_RATE)


def _handle_utterance(frames, mic_sample_rate: int) -> bool:
    """Returns False if this utterance was "bye jarvis" (caller should
    exit), True otherwise.

    One failed turn (speech-to-text / LLM / text-to-speech outage, quota, a
    dropped connection ...) must not end the whole voice session, so every
    step is guarded: the problem is printed on one line and the loop carries on.
    """
    try:
        text = transcribe(frames_to_wav_bytes(frames, mic_sample_rate))
    except Exception as exc:  # noqa: BLE001
        logger.error("Could not transcribe that: %s: %s", type(exc).__name__, exc)
        return True
    if not text.strip():
        return True

    _show(f"You: {text}")
    if EXIT_PHRASE in text.lower():
        try:
            _speak("Goodbye.")
        except Exception as exc:  # noqa: BLE001 — still exit even if the goodbye can't be spoken
            logger.error("Could not speak the goodbye: %s: %s", type(exc).__name__, exc)
        return False

    try:
        # Sensitive actions open a window on this computer that has to be clicked. See core/approval.py.
        reply = ask_jarvis(
            agent, text, THREAD_ID, principal=Principal.OWNER, channel=Channel.VOICE, on_interrupt=ask_in_popup
        ) or "I don't have a reply for that."
        _show(f"Jarvis: {reply}")
        _speak(reply)
    except Exception as exc:  # noqa: BLE001
        logger.error("That turn failed: %s: %s", type(exc).__name__, exc)
        try:
            _speak(friendly_error(exc))
        except Exception:  # noqa: BLE001 — speech itself is what's broken; nothing more to do
            pass
    return True


def _run_active_session() -> bool:
    """Runs the normal listen -> transcribe -> agent -> speak loop. Returns
    False when "bye jarvis" is heard (the whole program should exit), or True
    after a long silence, which locks Jarvis again until the PIN is entered."""
    vad = VoiceActivityDetector()
    print("Unlocked. Jarvis is listening.")
    try:
        _speak("I'm listening.")
    except Exception as exc:  # noqa: BLE001 - not being able to speak must not end the program
        logger.error("Could not speak: %s: %s", type(exc).__name__, exc)

    utterance_frames: list[int] = []
    silence_run = 0
    in_utterance = False
    last_activity = time.monotonic()
    max_samples = MAX_UTTERANCE_SECONDS * vad.sample_rate

    stream = sd.InputStream(
        samplerate=vad.sample_rate, channels=1, dtype="int16", blocksize=vad.frame_length
    )
    stream.start()

    try:
        while True:
            frame, _ = stream.read(vad.frame_length)
            frame = frame.flatten().tolist()

            if vad.is_speech(frame):
                in_utterance = True
                silence_run = 0
                utterance_frames.extend(frame)
            elif in_utterance:
                silence_run += 1
                utterance_frames.extend(frame)
            elif time.monotonic() - last_activity > settings.voice_idle_lock_seconds:
                print("Locked after a long silence.")
                return True

            # Background noise can look like endless speech, so an utterance also ends at a maximum length.
            if in_utterance and (silence_run >= SILENCE_FRAMES_TO_END_UTTERANCE or len(utterance_frames) >= max_samples):
                keep_going = _handle_utterance(utterance_frames, vad.sample_rate)
                if not keep_going:
                    return False
                utterance_frames = []
                in_utterance = False
                silence_run = 0
                last_activity = time.monotonic()
    finally:
        stream.stop()
        stream.close()
        vad.close()


def run() -> None:
    wrong_pins = 0
    while True:
        _wait_for_wake_word()

        if not prompt_for_pin():
            wrong_pins += 1
            print("Incorrect PIN.")
            if wrong_pins >= MAX_PIN_ATTEMPTS:
                print(f"Too many attempts. Locked for {PIN_LOCKOUT_SECONDS // 60} minutes.")
                time.sleep(PIN_LOCKOUT_SECONDS)
                wrong_pins = 0
            continue
        wrong_pins = 0

        keep_running = _run_active_session()
        if not keep_running:
            print("Jarvis is shutting down.")
            return


if __name__ == "__main__":
    run()
