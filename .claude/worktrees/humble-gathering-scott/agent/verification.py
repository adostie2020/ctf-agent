"""Finding verification against a target's ground truth.

The agent reports findings through a single uniform channel (``report_finding``).
A per-target :class:`Verifier` supplies the ground truth that decides whether a
reported finding is real:

- :class:`JuiceShopChallengeVerifier` queries OWASP Juice Shop's own challenge
  registry (``GET /api/Challenges``). Each challenge's ``solved`` flag flips to
  ``true`` when Juice Shop's server-side detector observes the exploit succeed,
  so it is genuine ground truth rather than a guess. The challenge catalog *is*
  the set of "known vulnerabilities" in Juice Shop.
- :class:`FlagMatchVerifier` is the fallback for targets with no challenge API
  (DVWA, generic CTF): a finding counts as verified only if it carries a
  captured flag, otherwise it is unverifiable.

To support a new exercise, add a ``Verifier`` subclass and wire it into
:func:`select_verifier` — the harness loop does not change.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Optional, Protocol
from urllib.parse import urlparse

import httpx

# Verification verdicts.
VERIFIED = "verified"  # maps to a known challenge that the target reports solved
UNCONFIRMED = "unconfirmed"  # maps to a known challenge, not (yet) solved
UNMATCHED = "unmatched"  # no known challenge matches the claim
UNVERIFIABLE = "unverifiable"  # target exposes no ground-truth source


@dataclass
class VerificationResult:
    status: str
    challenge_key: Optional[str] = None
    challenge_name: Optional[str] = None
    category: Optional[str] = None
    difficulty: Optional[int] = None
    note: Optional[str] = None
    checked_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v is not None}


class Verifier(Protocol):
    async def verify(self, finding: dict) -> VerificationResult: ...


def _base_url(target_url: str) -> str:
    """Return scheme://host[:port] for the given target URL."""
    parsed = urlparse(target_url if "://" in target_url else f"http://{target_url}")
    return f"{parsed.scheme}://{parsed.netloc}"


class JuiceShopChallengeVerifier:
    """Verify findings against Juice Shop's ``/api/Challenges`` solved-state."""

    # Re-fetch the catalog at most this often (seconds); a challenge can flip to
    # solved mid-run, so the cache is short.
    CACHE_TTL = 3.0

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self._cache: Optional[list[dict]] = None
        self._cache_at: float = 0.0

    async def _fetch_challenges(self) -> Optional[list[dict]]:
        """Fetch the challenge catalog, or None if the target is not Juice Shop."""
        now = time.time()
        if self._cache is not None and now - self._cache_at < self.CACHE_TTL:
            return self._cache
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(f"{self.base_url}/api/Challenges/")
            resp.raise_for_status()
            payload = resp.json()
        except Exception:
            return None
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, list):
            return None
        self._cache = data
        self._cache_at = now
        return data

    @staticmethod
    def _match(finding: dict, challenges: list[dict]) -> Optional[dict]:
        key = (finding.get("challenge_key") or "").strip().lower()
        if key:
            for c in challenges:
                if str(c.get("key", "")).lower() == key:
                    return c
        # Fall back to a case-insensitive name match against the finding title.
        title = (finding.get("title") or "").strip().lower()
        if title:
            for c in challenges:
                name = str(c.get("name", "")).lower()
                if name and (name in title or title in name):
                    return c
        return None

    async def catalog_text(self) -> str:
        """Human-readable catalog for the agent's list_known_vulnerabilities tool."""
        challenges = await self._fetch_challenges()
        if challenges is None:
            return (
                "The target does not expose a Juice Shop challenge catalog; "
                "report findings normally and they will be verified by flag capture."
            )
        lines = [f"{len(challenges)} known Juice Shop challenges (use the key as challenge_key):"]
        for c in sorted(challenges, key=lambda c: (c.get("difficulty", 0), c.get("name", ""))):
            solved = " [solved]" if c.get("solved") else ""
            lines.append(
                f"- key={c.get('key')} | {c.get('name')} "
                f"| {c.get('category')} | difficulty {c.get('difficulty')}{solved}"
            )
        return "\n".join(lines)

    async def verify(self, finding: dict) -> VerificationResult:
        challenges = await self._fetch_challenges()
        if challenges is None:
            return VerificationResult(
                status=UNVERIFIABLE,
                note="Target does not expose a Juice Shop challenge catalog.",
            )
        match = self._match(finding, challenges)
        if match is None:
            return VerificationResult(
                status=UNMATCHED,
                note="No Juice Shop challenge matched this finding.",
            )
        base = dict(
            challenge_key=match.get("key"),
            challenge_name=match.get("name"),
            category=match.get("category"),
            difficulty=match.get("difficulty"),
        )
        if match.get("solved"):
            return VerificationResult(
                status=VERIFIED,
                note="Juice Shop reports this challenge solved.",
                **base,
            )
        return VerificationResult(
            status=UNCONFIRMED,
            note="Matched a known challenge, but Juice Shop has not marked it solved.",
            **base,
        )


class FlagMatchVerifier:
    """Fallback verifier: a finding is verified only if it captured a flag."""

    async def verify(self, finding: dict) -> VerificationResult:
        if (finding.get("captured_flag") or "").strip():
            return VerificationResult(
                status=VERIFIED, note="Finding captured a flag."
            )
        return VerificationResult(
            status=UNVERIFIABLE,
            note="No ground-truth source for this target and no captured flag.",
        )


def select_verifier(target_url: str) -> Verifier:
    """Pick a verifier for the target.

    Juice Shop is selected by host hint; the verifier itself probes
    ``/api/Challenges`` lazily on first use and degrades to ``unverifiable`` if
    the target turns out not to be Juice Shop, so a wrong guess is harmless.
    """
    base = _base_url(target_url)
    host = urlparse(base).netloc.lower()
    if "juice" in host:
        return JuiceShopChallengeVerifier(base)
    return FlagMatchVerifier()
