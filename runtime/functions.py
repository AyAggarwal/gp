"""Functions: the one unit of agent work. A function is a prompt, tools and a typed output, run as a Pydantic AI
agent made durable by DBOS. The researcher, the screener, the judge and the coder are all Functions; they differ only
in prompt, tools and types.

Every call is one DBOS workflow (`run_function`). When it finishes, our own `runs` row records it, and each draft it
produced becomes a pending Review. DBOS only executes: its history can be deleted, ours is kept.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Generic, Literal, TypeVar

from dbos import DBOS
from pydantic import BaseModel
from pydantic_ai import Agent, Tool
from pydantic_ai.durable_exec.dbos import DBOSDurability, StepConfig
from pydantic_ai.models import Model
from sqlalchemy import Engine

from runtime.db import session
from runtime.models import Review, Run, now

In = TypeVar("In", bound=BaseModel)
Out = TypeVar("Out", bound=BaseModel)
Queue = Literal["interactive", "batch", "lab"]

MODEL_CALL_RETRIES: StepConfig = {"retries_allowed": True, "max_attempts": 8, "interval_seconds": 2.0}


def whole(output: BaseModel) -> dict[str, BaseModel]:
    """The default: the whole output is one draft."""
    return {"": output}


@dataclass(frozen=True)
class Function(Generic[In, Out]):
    name: str
    input: type[In]
    output: type[Out]
    instructions: str
    tools: Sequence[Tool[Any]] = ()
    queue: Queue = "batch"
    # Which parts of the output a person (or a calibrated judge) reviews; None: nothing is reviewed.
    drafts: Callable[[Out], Mapping[str, BaseModel]] | None = whole
    subject: Callable[[In], str | None] = field(default=lambda _i: None)

    @property
    def version(self) -> str:
        """Changes when anything the model sees changes: the prompt, the tools' schemas, the output schema."""
        seen = {
            "instructions": self.instructions,
            "tools": [{"name": t.name, "schema": t.function_schema.json_schema} for t in self.tools],
            "output": self.output.model_json_schema(),
        }
        return hashlib.sha256(json.dumps(seen, sort_keys=True).encode()).hexdigest()[:12]


@dataclass
class Catalog:
    """The installed functions and what runs them. Built once at startup, before DBOS launches."""

    engine: Engine
    model: Model
    model_name: str
    functions: dict[str, Function[Any, Any]] = field(default_factory=dict)
    agents: dict[str, Agent[Any, Any]] = field(default_factory=dict)

    def add(self, fn: Function[Any, Any]) -> None:
        if fn.name in self.functions:
            raise ValueError(f"two functions are named {fn.name!r}")
        self.functions[fn.name] = fn
        self.agents[fn.name] = Agent(
            self.model,
            name=fn.name,
            instructions=fn.instructions,
            tools=list(fn.tools),
            output_type=fn.output,
            capabilities=[DBOSDurability(model_step_config=MODEL_CALL_RETRIES)],
        )


_catalog: Catalog | None = None


def install(catalog: Catalog) -> None:
    global _catalog
    _catalog = catalog


def catalog() -> Catalog:
    if _catalog is None:
        raise RuntimeError("no functions installed: call runtime.functions.install() before launching DBOS")
    return _catalog


def prompt_for(value: BaseModel) -> str:
    return "Input:\n" + value.model_dump_json(indent=2)


@DBOS.workflow(name="run_function")
async def run_function(name: str, inputs: dict[str, Any]) -> dict[str, Any]:
    """Run one function durably and record it. Returns the output as JSON."""
    cat = catalog()
    fn = cat.functions[name]
    value = fn.input.model_validate(inputs)
    run_id = DBOS.workflow_id or ""
    started = await DBOS.run_step_async(None, _now_iso)  # recorded, so recovery keeps the original start
    try:
        result = await cat.agents[name].run(prompt_for(value))
    except Exception as exc:
        await DBOS.run_step_async(None, _record, run_id, name, inputs, None, f"{type(exc).__name__}: {exc}", started)
        raise
    output: dict[str, Any] = result.output.model_dump(mode="json")
    await DBOS.run_step_async(None, _record, run_id, name, inputs, output, None, started)
    return output


def _now_iso() -> str:
    return now().isoformat()


def _record(
    run_id: str, name: str, inputs: dict[str, Any], output: dict[str, Any] | None, error: str | None, started: str
) -> None:
    """Write our run row and one pending review per draft, in one transaction; idempotent on the run id."""
    cat = catalog()
    fn = cat.functions[name]
    with session(cat.engine) as s:
        if s.get(Run, run_id) is not None:
            return
        s.add(
            Run(
                id=run_id,
                function=name,
                version=fn.version,
                model=cat.model_name,
                input=inputs,
                output=output,
                status="failed" if error else "succeeded",
                error=error,
                subject=fn.subject(fn.input.model_validate(inputs)),
                started_at=datetime.fromisoformat(started),
                finished_at=now(),
            )
        )
        s.flush()
        if output is not None and fn.drafts is not None:
            for item, draft in fn.drafts(fn.output.model_validate(output)).items():
                s.add(Review(run_id=run_id, function=name, item=item, proposed=draft.model_dump(mode="json")))
