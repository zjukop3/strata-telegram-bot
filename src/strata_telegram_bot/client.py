'''Async client for a locally running Strata inference server.

Strata exposes an OpenAI-style HTTP surface on localhost. This module wraps the
only two endpoints the bot needs -- GET /models and POST /chat/completions --
so the rest of the code never touches raw JSON.
'''

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Iterable, Sequence

import httpx

DEFAULT_BASE_URL = 'http://127.0.0.1:8080/v1'
DEFAULT_MODEL = 'local'


class StrataError(RuntimeError):
    '''Raised when the Strata server is unreachable or answers with an error.'''


@dataclass(slots=True)
class Message:
    '''One chat message in the shape the OpenAI-style API expects.'''

    role: str
    content: str

    def as_payload(self) -> dict[str, str]:
        return {'role': self.role, 'content': self.content}


@dataclass(slots=True)
class StrataClient:
    '''Thin, dependency-light wrapper around the local Strata HTTP API.'''

    base_url: str = DEFAULT_BASE_URL
    model: str = DEFAULT_MODEL
    api_key: str | None = None
    timeout: float = 300.0
    _http: httpx.AsyncClient | None = field(default=None, repr=False, compare=False)

    # -- plumbing ---------------------------------------------------------
    def _headers(self) -> dict[str, str]:
        headers = {'Content-Type': 'application/json', 'Accept': 'application/json'}
        if self.api_key:
            headers['Authorization'] = f'Bearer {self.api_key}'
        return headers

    @property
    def http(self) -> httpx.AsyncClient:
        if self._http is None or self._http.is_closed:
            self._http = httpx.AsyncClient(
                base_url=self.base_url.rstrip('/') + '/',
                timeout=httpx.Timeout(self.timeout, connect=10.0),
            )
        return self._http

    async def aclose(self) -> None:
        if self._http is not None and not self._http.is_closed:
            await self._http.aclose()
        self._http = None

    async def __aenter__(self) -> StrataClient:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    @staticmethod
    def _raise_for(resp: httpx.Response) -> None:
        if resp.is_success:
            return
        detail = resp.text[:500]
        try:
            data: Any = resp.json()
        except ValueError:
            data = None
        if isinstance(data, dict):
            err = data.get('error')
            if isinstance(err, dict) and err.get('message'):
                detail = str(err['message'])
            elif isinstance(err, str):
                detail = err
            elif data.get('detail'):
                detail = str(data['detail'])
        raise StrataError(f'Strata returned HTTP {resp.status_code}: {detail}')

    def _payload(
        self,
        messages: Iterable[Message],
        *,
        stream: bool,
        temperature: float,
        max_tokens: int,
        model: str | None,
    ) -> dict[str, Any]:
        return {
            'model': model or self.model,
            'messages': [m.as_payload() for m in messages],
            'stream': stream,
            'temperature': temperature,
            'max_tokens': max_tokens,
        }

    # -- endpoints --------------------------------------------------------
    async def list_models(self) -> list[str]:
        '''Return the model ids the local Strata server reports.'''
        try:
            resp = await self.http.get('models', headers=self._headers())
        except httpx.HTTPError as exc:
            raise StrataError(f'cannot reach Strata at {self.base_url}: {exc}') from exc
        self._raise_for(resp)
        try:
            payload: Any = resp.json()
        except ValueError as exc:
            raise StrataError('Strata returned a non-JSON /models response') from exc

        items = payload.get('data') if isinstance(payload, dict) else payload
        if not isinstance(items, list):
            return []

        ids: list[str] = []
        for item in items:
            if isinstance(item, dict):
                ident = item.get('id') or item.get('name')
                if isinstance(ident, str) and ident:
                    ids.append(ident)
            elif isinstance(item, str):
                ids.append(item)
        return ids

    async def health(self) -> bool:
        '''True when the local server answers, False otherwise.'''
        try:
            await self.list_models()
        except StrataError:
            return False
        return True

    async def chat(
        self,
        messages: Sequence[Message],
        *,
        model: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 1024,
    ) -> str:
        '''Blocking (non-streamed) completion, returns the assistant text.'''
        payload = self._payload(
            messages,
            stream=False,
            temperature=temperature,
            max_tokens=max_tokens,
            model=model,
        )
        try:
            resp = await self.http.post('chat/completions', json=payload, headers=self._headers())
        except httpx.HTTPError as exc:
            raise StrataError(f'cannot reach Strata at {self.base_url}: {exc}') from exc
        self._raise_for(resp)
        try:
            data = resp.json()
            content = data['choices'][0]['message']['content']
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise StrataError('unexpected /chat/completions response shape') from exc
        return content or ''

    async def stream_chat(
        self,
        messages: Sequence[Message],
        *,
        model: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 1024,
    ) -> AsyncIterator[str]:
        '''Yield assistant text deltas as they arrive (SSE).'''
        payload = self._payload(
            messages,
            stream=True,
            temperature=temperature,
            max_tokens=max_tokens,
            model=model,
        )
        headers = self._headers() | {'Accept': 'text/event-stream'}
        try:
            async with self.http.stream(
                'POST', 'chat/completions', json=payload, headers=headers
            ) as resp:
                if not resp.is_success:
                    await resp.aread()
                    self._raise_for(resp)

                async for raw in resp.aiter_lines():
                    line = raw.strip()
                    if not line or line.startswith(':'):
                        continue
                    if line.startswith('data:'):
                        line = line[5:].strip()
                    if line == '[DONE]':
                        return
                    try:
                        chunk: Any = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(chunk, dict):
                        continue
                    for choice in chunk.get('choices') or []:
                        if not isinstance(choice, dict):
                            continue
                        delta = choice.get('delta') or {}
                        text = delta.get('content') if isinstance(delta, dict) else None
                        if text:
                            yield text
        except httpx.HTTPError as exc:
            raise StrataError(f'cannot reach Strata at {self.base_url}: {exc}') from exc
