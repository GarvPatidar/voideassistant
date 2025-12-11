#!/usr/bin/env python3
"""
Jarvis — Desktop Voice Assistant (single file)
- Modern OpenAI Responses API (openai.OpenAI)
- Cross-platform TTS (pyttsx3) with fallbacks
- SpeechRecognition with ambient-noise adjust
- Basic multi-turn history (short)
- Safe file saving of responses
"""

import os
import re
import sys
import webbrowser
import datetime
import logging
import random
import time
from typing import List

import speech_recognition as sr
import pyttsx3
from openai import OpenAI

# -------------------- Config / Auth --------------------
# Prefer environment variable; fallback to config.py if present (not recommended for public repos)
API_KEY = os.environ.get("OPENAI_API_KEY")
if not API_KEY:
    try:
        from config import apikey as API_KEY  # type: ignore
    except Exception:
        API_KEY = None

if not API_KEY:
    print("ERROR: Set OPENAI_API_KEY env var or create config.py with apikey variable.")
    sys.exit(1)

client = OpenAI(api_key=API_KEY)

# Choose available model (change if needed)
MODEL = "gpt-4o-mini"       # change to gpt-3.5-turbo or other if you don't have access
OPENAI_TIMEOUT = 15        # secs
MAX_HISTORY_TURNS = 6
LOG_LEVEL = logging.INFO

# -------------------- Logging --------------------
logging.basicConfig(level=LOG_LEVEL, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("jarvis")

# -------------------- TTS --------------------
def init_tts():
    try:
        eng = pyttsx3.init()
        rate = eng.getProperty("rate")
        eng.setProperty("rate", max(120, rate - 20))
        return eng
    except Exception as e:
        logger.warning("pyttsx3 init failed: %s", e)
        return None

_tts = init_tts()

def say(text: str):
    text = (text or "").strip()
    if not text:
        return
    try:
        if _tts:
            _tts.say(text)
            _tts.runAndWait()
        else:
            # platform fallback
            if sys.platform == "darwin":
                os.system(f'say "{text}"')
            elif sys.platform.startswith("linux"):
                os.system(f'espeak "{text}" >/dev/null 2>&1 || true')
            elif sys.platform.startswith("win"):
                script = text.replace('"', '\\"')
                cmd = f'Add-Type -AssemblyName System.speech; (New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak("{script}")'
                os.system(f'powershell -Command "{cmd}"')
            else:
                print(text)
    except Exception:
        logger.exception("TTS error")
        print(text)

# -------------------- Speech recognition --------------------
def take_command(timeout=6, phrase_time_limit=10) -> str:
    r = sr.Recognizer()
    try:
        with sr.Microphone() as source:
            logger.debug("Adjusting for ambient noise...")
            r.adjust_for_ambient_noise(source, duration=1.0)
            logger.debug("Listening...")
            try:
                audio = r.listen(source, timeout=timeout, phrase_time_limit=phrase_time_limit)
            except sr.WaitTimeoutError:
                logger.debug("Listen timed out")
                return ""
    except Exception as e:
        logger.exception("Microphone error (is pyaudio installed?)")
        return ""

    try:
        query = r.recognize_google(audio, language="en-IN")
        logger.info("Recognized: %s", query)
        return query
    except sr.UnknownValueError:
        logger.debug("Could not understand audio")
        return ""
    except sr.RequestError as e:
        logger.exception("Speech API error: %s", e)
        return ""

# -------------------- Chat history helpers --------------------
chat_history: List[dict] = []

def append_history(user_msg: str, assistant_msg: str):
    chat_history.append({"user": user_msg, "assistant": assistant_msg})
    if len(chat_history) > MAX_HISTORY_TURNS:
        del chat_history[0: len(chat_history) - MAX_HISTORY_TURNS]

def build_history_prompt(user_input: str) -> str:
    lines = []
    for pair in chat_history:
        lines.append(f"User: {pair['user']}")
        lines.append(f"Assistant: {pair['assistant']}")
    lines.append(f"User: {user_input}")
    lines.append("Assistant:")
    return "\n".join(lines)

# -------------------- OpenAI (Responses API) --------------------
def openai_ask(prompt: str) -> str:
    try:
        full_prompt = build_history_prompt(prompt)
        logger.debug("Sending prompt (len=%d)", len(full_prompt))
        resp = client.responses.create(
            model=MODEL,
            input=full_prompt,
            max_output_tokens=400,
            temperature=0.7,
            timeout=OPENAI_TIMEOUT
        )
        text = getattr(resp, "output_text", None)
        if not text:
            parts = []
            for item in getattr(resp, "output", []) or []:
                if isinstance(item, dict):
                    content = item.get("content")
                    if isinstance(content, list):
                        for c in content:
                            if isinstance(c, dict) and c.get("type") == "output_text":
                                parts.append(c.get("text", ""))
                    elif isinstance(content, str):
                        parts.append(content)
            text = "\n".join(p for p in parts if p).strip()
        text = (text or "").strip()
        if not text:
            return "I couldn't generate a reply right now."
        append_history(prompt, text)
        return text
    except Exception:
        logger.exception("OpenAI API error")
        return "Sorry, I'm having trouble contacting the AI right now. Try again later."

# -------------------- Utilities & Commands --------------------
SITES = {
    "youtube": "https://www.youtube.com",
    "wikipedia": "https://www.wikipedia.org",
    "google": "https://www.google.com",
    "github": "https://www.github.com",
}

def safe_filename_from_text(text: str, max_len: int = 60) -> str:
    s = re.sub(r'[^A-Za-z0-9_\- ]', '', (text or "")).strip()
    s = s.replace(" ", "_")
    if not s:
        s = f"prompt_{random.randint(1000,9999)}"
    return s[:max_len]

def open_site_by_keyword(q_lower: str) -> bool:
    for key, url in SITES.items():
        if re.search(rf"\b(open|go to|launch)\s+{re.escape(key)}\b", q_lower):
            webbrowser.open(url)
            say(f"Opening {key}")
            return True
    return False

def play_music_file(path: str) -> bool:
    try:
        if os.path.isfile(path):
            if sys.platform == "darwin":
                os.system(f'open "{path}"')
            elif sys.platform.startswith("linux"):
                os.system(f'xdg-open "{path}" >/dev/null 2>&1 || vlc "{path}" &')
            elif sys.platform.startswith("win"):
                os.startfile(path)
            say("Playing music")
            return True
        else:
            say("Music file not found")
            return False
    except Exception:
        logger.exception("Failed to play music")
        say("Unable to play music")
        return False

def handle_query(query: str):
    q = (query or "").strip()
    if not q:
        return

    q_lower = q.lower()

    # 1) open site
    if open_site_by_keyword(q_lower):
        return

    # 2) tell time
    if re.search(r"\b(the time|what time|time)\b", q_lower):
        now = datetime.datetime.now()
        say(f"It's {now.strftime('%I:%M %p')}")
        return

    # 3) play music (customize path)
    if re.search(r"\b(play|open)\s+(music|song)\b", q_lower):
        music_path = os.path.expanduser("~/Downloads/downfall-21371.mp3")
        play_music_file(music_path)
        return

    # 4) open app example (macOS)
    if re.search(r"\bopen\s+facetime\b", q_lower):
        if sys.platform == "darwin":
            os.system("open /System/Applications/FaceTime.app")
            say("Opening FaceTime")
        else:
            say("FaceTime only available on macOS")
        return

    # 5) reset chat
    if re.search(r"\b(reset chat|clear chat)\b", q_lower):
        chat_history.clear()
        say("Chat history cleared")
        return

    # 6) quit
    if re.search(r"\b(quit|exit|shutdown|goodbye)\b", q_lower):
        say("Goodbye. Shutting down.")
        sys.exit(0)

    # 7) fallback to AI
    say("Let me think...")
    answer = openai_ask(q)
    say(answer)

    safe_fn = safe_filename_from_text(q)[:50]
    os.makedirs("Openai", exist_ok=True)
    try:
        with open(os.path.join("Openai", f"{safe_fn}.txt"), "w", encoding="utf-8") as f:
            f.write(answer)
    except Exception:
        logger.exception("Failed to save response file")

# -------------------- Main loop --------------------
def main_loop():
    say("Jarvis is online")
    try:
        while True:
            print("Listening...")
            q = take_command()
            if q and len(q.strip()) < 2:
                q = ""
            handle_query(q)
            time.sleep(0.2)
    except KeyboardInterrupt:
        say("Shutting down. Bye.")
        sys.exit(0)

if __name__ == "__main__":
    main_loop()
