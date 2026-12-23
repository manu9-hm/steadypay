"""A pretend bank for development and drills. Never deployed to production.

PUT /faults makes it slow or broken. Its answer depends only on the request, so it gives
the same answer to a repeated transfer even after a restart.
"""

import asyncio
import random
from uuid import UUID

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

app = FastAPI(title="Bank simulator")


class Faults(BaseModel):
    error_rate: float = Field(0, ge=0, le=1)
    latency_ms: int = Field(20, ge=0, le=30_000)


class Transfer(BaseModel):
    amount_paise: int


faults = Faults()


@app.put("/faults")
async def set_faults(new: Faults) -> Faults:
    global faults
    faults = new
    return faults


@app.put("/transfers/{payment_id}")
async def transfer(payment_id: UUID, body: Transfer) -> dict[str, str]:
    await asyncio.sleep(faults.latency_ms / 1000)
    if random.random() < faults.error_rate:
        raise HTTPException(503, "bank unavailable")
    # Amounts ending in 13 paise are always declined, so tests can ask for a decline.
    return {"result": "declined" if body.amount_paise % 100 == 13 else "approved"}


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}
