"""EXPERIMENTAL pronunciation evidence from a Whisper decoder (not validated on children).

Idea: a speech model's confidence mixes two things - what the SOUND says and what the
language model GUESSES from context. To isolate the sound, score the same words twice:

    lp_audio = log P(word | real audio,  previous words)
    lp_prior = log P(word | silence,     previous words)   # the "next-word guess" alone
    gain     = lp_audio - lp_prior                           # evidence the sound adds

Two uses:
  * word_scores(audio, text)        -> per-word gain for ANY utterance (seamless marking)
  * drill(audio, target, confusables) -> how strongly the audio supports the target word
                                         over look-alike words (minimal pairs)

Whisper is used only as a scorer here (teacher forcing); transcription is still Auden.
Thresholds below are placeholders; they MUST be calibrated against teacher ratings.
"""
import re

import numpy as np
import torch
from transformers import WhisperForConditionalGeneration, WhisperProcessor

SR = 16000
LAMBDA = 0.5  # placeholder: how much of the language prior to subtract in drills (see test_lambda.py)

# Minimal-pair drill list: target -> look-alike words the audio could be confused with.
DRILL_WORDS = {
    "ship": ["sheep", "sip", "chip"],
    "sheep": ["ship", "sleep", "cheap"],
    "three": ["tree", "free", "she"],
    "think": ["sink", "thing", "tick"],
    "cat": ["cap", "can", "cut"],
    "red": ["led", "wed", "rat"],
    "fish": ["fit", "fist", "dish"],
    "apple": ["able", "maple", "ample"],
}


def _softmax(x):
    x = np.asarray(x, dtype=np.float64)
    e = np.exp(x - x.max())
    return e / e.sum()


class PronScorer:
    def __init__(self, name: str = "openai/whisper-small"):
        torch.set_grad_enabled(False)
        self.proc = WhisperProcessor.from_pretrained(name)
        self.model = WhisperForConditionalGeneration.from_pretrained(name).eval()
        self.tok = self.proc.tokenizer
        self.prefix = self.tok.convert_tokens_to_ids(
            ["<|startoftranscript|>", "<|en|>", "<|transcribe|>", "<|notimestamps|>"]
        )
        self.eot = self.tok.eos_token_id
        self._silence = self._encode(np.zeros(SR, dtype=np.float32))  # audio-free prior

    # -- model plumbing -------------------------------------------------------
    def _encode(self, audio: np.ndarray):
        audio = np.asarray(audio, dtype=np.float32)[: 30 * SR]
        feats = self.proc.feature_extractor(audio, sampling_rate=SR, return_tensors="pt").input_features
        return self.model.model.encoder(feats).last_hidden_state

    def _token_logprobs(self, enc, tokens):
        seq = torch.tensor([self.prefix + tokens])
        hidden = self.model.model.decoder(input_ids=seq, encoder_hidden_states=enc).last_hidden_state
        lp = torch.log_softmax(self.model.proj_out(hidden)[0].float(), dim=-1)
        n0 = len(self.prefix)
        return [lp[n0 + k - 1, tokens[k]].item() for k in range(len(tokens))]

    def _enc(self, text: str):
        return self.tok.encode(text, add_special_tokens=False)

    # -- seamless marking: per-word evidence for any utterance ---------------------
    @staticmethod
    def _sentence_case(words):
        words = [("I" if w == "i" else w) for w in (w.lower() for w in words)]
        if words:
            words[0] = words[0][:1].upper() + words[0][1:]
        return words

    def word_scores(self, audio: np.ndarray, text: str):
        words = re.findall(r"[A-Za-zÀ-ỹ']+", text)
        if not words:
            return []
        words = self._sentence_case(words)
        per_word = [self._enc(" " + w) for w in words]
        flat = [t for toks in per_word for t in toks]
        enc = self._encode(audio)
        la = self._token_logprobs(enc, flat)
        lp = self._token_logprobs(self._silence, flat)
        out, i = [], 0
        for w, toks in zip(words, per_word):
            n = len(toks)
            a, p = sum(la[i:i + n]), sum(lp[i:i + n])
            if a < -1.0 and w[:1].islower():
                # Auden returns lowercase text; names and nouns like "English" would be unfairly
                # penalised for missing capitals. Re-score this one word capitalised, same context.
                cap = self._enc(" " + w.capitalize())
                ctx = flat[:i]
                a2 = sum(self._token_logprobs(enc, ctx + cap)[len(ctx):])
                if a2 > a:
                    a, p = a2, sum(self._token_logprobs(self._silence, ctx + cap)[len(ctx):])
            out.append({"word": w, "lp_audio": round(a, 2), "lp_prior": round(p, 2), "gain": round(a - p, 2)})
            i += n
        return out

    # -- drill: does the audio support the target over look-alikes? ------------------
    def drill(self, audio: np.ndarray, target: str, confusables=None, lam: float = LAMBDA):
        """lam = how much of the language prior to remove: 0 = raw model, 1 = fully removed."""
        cands = [target.lower()] + [c.lower() for c in (confusables or DRILL_WORDS.get(target.lower(), []))]
        enc = self._encode(audio)
        la, lp = [], []
        for c in cands:
            toks = self._enc(" " + c.capitalize() + ".") + [self.eot]
            la.append(sum(self._token_logprobs(enc, toks)))
            lp.append(sum(self._token_logprobs(self._silence, toks)))
        la_a, lp_a = np.array(la), np.array(lp)
        raw = _softmax(la_a)  # includes the language model's word-frequency preference
        corrected = _softmax(la_a - lam * lp_a)  # prior partly (lam) removed
        return {
            "target": cands[0],
            "lam": lam,
            "candidates": [
                {"word": c, "raw": float(r), "corrected": float(k), "gain": float(a - p),
                 "lp_audio": float(a), "lp_prior": float(p)}
                for c, r, k, a, p in zip(cands, raw, corrected, la, lp)
            ],
            "p_raw": float(raw[0]),
            "p_corrected": float(corrected[0]),
            "best": cands[int(np.argmax(corrected))],
        }


def verdict(p_corrected: float) -> str:
    """Placeholder cut-offs - calibrate against teacher ratings before trusting."""
    if p_corrected >= 0.6:
        return "good"
    if p_corrected >= 0.3:
        return "close"
    return "try_again"
