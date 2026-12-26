"""Share the gateway request and token budget across Harbor trials in one process."""

import asyncio
import base64
import hashlib
import json
import math
import struct
from collections import deque
from dataclasses import dataclass
from weakref import WeakKeyDictionary


REQUEST_LIMIT = 20
TOKEN_LIMIT = 200_000
MODEL_TOKEN_LIMITS = {'v-flash': 80_000, 'v-swift': 66_700, 'v-pro': 53_300}
WINDOW_SECONDS = 60
_budgets = WeakKeyDictionary()


def estimate_tokens(messages, tools, max_tokens):
    image_tokens = 0
    text_messages = []
    for message in messages:
        content = message.get('content')
        if isinstance(content, list):
            parts = []
            for part in content:
                if part['type'] != 'image_url':
                    parts.append(part)
                    continue
                data = part['image_url']['url']
                try:
                    if not data.startswith('data:image/png;base64,'):
                        raise ValueError('Image dimensions are unavailable.')
                    prefix = base64.b64decode(data.split(',', 1)[1][:32])
                    width, height = struct.unpack('!II', prefix[16:24])
                    image_tokens += math.ceil(width * height / 1024) + 100
                except (ValueError, struct.error):
                    image_tokens += 4100
            text_messages.append({**message, 'content': parts})
        else:
            text_messages.append(message)
    request = json.dumps([text_messages, tools], ensure_ascii=False, separators=(',', ':'))
    return math.ceil(len(request.encode('utf-8')) / 2.5) + 256 + image_tokens + max_tokens


@dataclass
class Reservation:
    started: float
    model: str
    tokens: int
    model_tokens_at_admission: int
    total_tokens_at_admission: int

    def record_usage(self, usage):
        if usage is not None and usage.prompt_tokens is not None and usage.completion_tokens is not None:
            self.tokens = usage.prompt_tokens + usage.completion_tokens


class GatewayBudget:
    def __init__(self, models):
        self.model_limits = MODEL_TOKEN_LIMITS if len(models) == len(MODEL_TOKEN_LIMITS) else {}
        self.window = deque()
        self.cooldown = 0.0

    def reserve(self, now, model, tokens):
        while self.window and self.window[0].started <= now - WINDOW_SECONDS:
            self.window.popleft()
        if now < self.cooldown:
            return None, self.cooldown - now
        limit = self.model_limits.get(model, TOKEN_LIMIT)
        total = sum(item.tokens for item in self.window)
        model_total = sum(item.tokens for item in self.window if item.model == model)
        if tokens > limit:
            return None, math.inf
        count = len(self.window)
        if count < REQUEST_LIMIT and total + tokens <= TOKEN_LIMIT and model_total + tokens <= limit:
            entry = Reservation(now, model, tokens, model_total + tokens, total + tokens)
            self.window.append(entry)
            return entry, 0.0
        for entry in self.window:
            count -= 1
            total -= entry.tokens
            if entry.model == model:
                model_total -= entry.tokens
            if count < REQUEST_LIMIT and total + tokens <= TOKEN_LIMIT and model_total + tokens <= limit:
                return None, entry.started + WINDOW_SECONDS - now

    async def acquire(self, models, tokens, deadline):
        clock = asyncio.get_running_loop().time
        while clock() < deadline:
            now = clock()
            delays = []
            for model in models:
                reservation, delay = self.reserve(now, model, tokens)
                if reservation is not None:
                    return reservation
                delays.append(delay)
            earliest = min(delays)
            if not math.isfinite(earliest):
                return None
            # Recheck sooner: an in-flight reservation can shrink once the gateway reports usage.
            await asyncio.sleep(min(earliest, 1, deadline - now))
        return None

    def defer(self, seconds):
        self.cooldown = max(self.cooldown, asyncio.get_running_loop().time() + seconds)


def shared_budget(base_url, api_key, models):
    identity = (base_url.rstrip('/'), hashlib.sha256(api_key.encode()).digest())
    budgets = _budgets.setdefault(asyncio.get_running_loop(), {})
    if identity not in budgets:
        budgets[identity] = GatewayBudget(models)
    return budgets[identity]
