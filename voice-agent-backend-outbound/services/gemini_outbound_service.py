"""Gemini Live helpers for outbound calls.

Contains:
- Audio transcoding between Twilio (8 kHz μ-law) and Gemini (16 kHz / 24 kHz PCM)
- System-prompt assembly from an agent's per-stage prompt fields
- The Gemini Live `setup` message builder

The audio math mirrors the proven inbound bridge so call quality is identical.
"""

import base64

import numpy as np

from config import settings
from models.outbound_agent import OutboundAgent

# ── Audio: μ-law <-> PCM and resampling ─────────────────────────────────────
MU_LAW_BIAS = 0x84
MU_LAW_CLIP = 32635


def _pcm16_to_numpy(pcm: bytes) -> np.ndarray:
    if not pcm:
        return np.array([], dtype=np.int16)
    return np.frombuffer(pcm, dtype=np.int16)


def resample_pcm16(pcm: bytes, input_rate: int, output_rate: int) -> bytes:
    if not pcm or input_rate == output_rate:
        return pcm
    samples = _pcm16_to_numpy(pcm).astype(np.float32)
    if samples.size == 0:
        return b""
    target_length = max(1, int(round(samples.size * output_rate / input_rate)))
    x_old = np.linspace(0.0, samples.size - 1, num=samples.size, dtype=np.float32)
    x_new = np.linspace(0.0, samples.size - 1, num=target_length, dtype=np.float32)
    resampled = np.interp(x_new, x_old, samples)
    return np.clip(resampled, -32768, 32767).astype(np.int16).tobytes()


def mulaw_to_pcm16(mulaw_bytes: bytes) -> bytes:
    if not mulaw_bytes:
        return b""
    mulaw = np.frombuffer(mulaw_bytes, dtype=np.uint8)
    u = np.bitwise_not(mulaw)
    sign = u & 0x80
    exponent = (u >> 4) & 0x07
    mantissa = u & 0x0F
    magnitude = ((mantissa.astype(np.int32) << 3) + MU_LAW_BIAS) << exponent
    pcm = magnitude - MU_LAW_BIAS
    pcm = np.where(sign != 0, -pcm, pcm)
    return pcm.astype(np.int16).tobytes()


def pcm16_to_mulaw(pcm_bytes: bytes) -> bytes:
    if not pcm_bytes:
        return b""
    pcm = _pcm16_to_numpy(pcm_bytes).astype(np.int32)
    sign = np.where(pcm < 0, 0x80, 0).astype(np.uint8)
    magnitude = np.minimum(np.abs(pcm), MU_LAW_CLIP) + MU_LAW_BIAS
    exponent = np.zeros_like(magnitude, dtype=np.uint8)
    exp_mask = 0x4000
    for exp in range(7, -1, -1):
        mask = (magnitude & exp_mask) != 0
        exponent = np.where(mask & (exponent == 0), exp, exponent)
        exp_mask >>= 1
    mantissa = ((magnitude >> (exponent + 3)) & 0x0F).astype(np.uint8)
    ulaw = np.bitwise_not(sign | (exponent << 4) | mantissa)
    return ulaw.astype(np.uint8).tobytes()


def twilio_payload_to_gemini_pcm(payload_b64: str) -> bytes:
    """Twilio inbound media (base64 μ-law @ 8 kHz) -> PCM16 @ 16 kHz for Gemini."""
    mulaw_audio = base64.b64decode(payload_b64)
    pcm_8k = mulaw_to_pcm16(mulaw_audio)
    return resample_pcm16(pcm_8k, settings.TWILIO_SAMPLE_RATE, settings.GEMINI_INPUT_SAMPLE_RATE)


def gemini_pcm_to_twilio_payload(pcm_24k: bytes) -> str:
    """Gemini output (PCM16 @ 24 kHz) -> base64 μ-law @ 8 kHz for Twilio."""
    pcm_8k = resample_pcm16(pcm_24k, settings.GEMINI_OUTPUT_SAMPLE_RATE, settings.TWILIO_SAMPLE_RATE)
    mulaw_audio = pcm16_to_mulaw(pcm_8k)
    return base64.b64encode(mulaw_audio).decode("ascii")


# ── Prompt assembly ─────────────────────────────────────────────────────────
def build_system_prompt(agent: OutboundAgent, contact_name: str | None = None) -> str:
    """Assemble a single system instruction from the agent's stage prompts.

    This is an OUTBOUND call: the agent dials and must open the conversation.
    """
    greeting_name = contact_name.strip() if contact_name else "there"
    sections: list[str] = [
        f"You are {agent.agent_name}, an outbound voice agent making a sales/qualification "
        f"call. You are CALLING the prospect — you speak first. Be warm, concise, and natural. "
        f"Keep responses to 1-3 short sentences (voice-friendly). Never sound robotic or read a "
        f"script verbatim.",
    ]
    if agent.objective:
        sections.append(f"OBJECTIVE:\n{agent.objective}")
    sections.append(
        f"The person you are calling is named '{greeting_name}'. "
        f"Open by greeting them by name if known."
    )
    if agent.opening_prompt:
        sections.append(f"OPENING:\n{agent.opening_prompt}")
    if agent.qualification_prompt:
        sections.append(f"QUALIFICATION:\n{agent.qualification_prompt}")
    if agent.objection_prompt:
        sections.append(f"HANDLING OBJECTIONS:\n{agent.objection_prompt}")
    if agent.closing_prompt:
        sections.append(f"CLOSING:\n{agent.closing_prompt}")
    sections.append(
        "GENERAL RULES:\n"
        "* If the prospect is not interested, thank them politely and end the call.\n"
        "* Never be pushy or repeat a request the prospect declined.\n"
        "* If you reach voicemail, leave a brief friendly message and stop."
    )
    return "\n\n".join(sections)


def build_setup_message(
    system_prompt: str,
    voice_name: str | None,
    session_handle: str | None = None,
) -> dict:
    """Build the Gemini Live `setup` message for an outbound session."""
    return {
        "setup": {
            "model": settings.GEMINI_MODEL,
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {
                        "prebuiltVoiceConfig": {"voiceName": voice_name or "Charon"}
                    }
                },
                "temperature": 0.7,
                "maxOutputTokens": 4096,
            },
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "realtimeInputConfig": {
                "automaticActivityDetection": {
                    "disabled": False,
                    "startOfSpeechSensitivity": "START_SENSITIVITY_LOW",
                    "endOfSpeechSensitivity": "END_SENSITIVITY_LOW",
                    "prefixPaddingMs": 100,
                    "silenceDurationMs": 500,
                },
                "activityHandling": "START_OF_ACTIVITY_INTERRUPTS",
                "turnCoverage": "TURN_INCLUDES_ONLY_ACTIVITY",
            },
            "sessionResumption": {"handle": session_handle} if session_handle else {},
            "contextWindowCompression": {
                "slidingWindow": {"targetTokens": 20000},
                "triggerTokens": 40000,
            },
            "inputAudioTranscription": {},
            "outputAudioTranscription": {},
        }
    }
