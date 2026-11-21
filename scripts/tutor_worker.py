"""Run the tutor worker: take queued hint requests from Postgres and answer them.

Usage:
    python scripts/tutor_worker.py                 # run until Ctrl+C (finishes the current hint)
    python scripts/tutor_worker.py --drain         # answer everything queued, then exit
    python scripts/tutor_worker.py --model ollama/qwen2.5-coder:1.5b-instruct-fp16
    python scripts/tutor_worker.py --model groq/<model>   # hints from Groq, needs GROQ_API_KEY

It loads the model and the embedder at start and keeps them loaded while it runs (Ollama
unloads them by itself 10 minutes after it stops). It stops at once if the model can't be
reached: running without it would give only the teacher's hints, silently (docs/tutor.md §4).

A groq/ model runs on Groq's servers, so the hint prompt (the problem, the student's code and
question) leaves this machine. The embedder for the note search still runs in Ollama. At start
it asks Groq for one token, so a wrong key or model name stops it at once. Later failures (a
rate limit, Groq down) give that student the teacher's hint, as for any failed model call.

With TUTOR_MODE=teacher it loads no model at all and answers every request with the teacher's
hint for its level, on purpose and openly: the web UI says so too (docs/deploy.md §9).
"""

from __future__ import annotations

import argparse
import logging
import threading
import time
from collections.abc import Callable

from sqlalchemy.exc import OperationalError

from codetutor.db.engine import make_engine
from codetutor.evals.clients import ChatClient, ModelError, make_client, make_embedder
from codetutor.settings import tutor_mode, tutor_model
from codetutor.tutor.loop import Tutor, run_tutor_worker
from codetutor.tutor.notes import DEFAULT_EMBEDDER
from codetutor.tutor.service import TutorConfig
from codetutor.worker.loop import WorkerStoppedError
from worker import install_stop_handlers  # scripts/worker.py, the same folder

log = logging.getLogger("tutor")
TUTOR_PROVIDERS = ("ollama/", "groq/")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--drain", action="store_true", help="exit when the queue is empty")
    parser.add_argument(
        "--model",
        default=tutor_model(),
        help="an ollama/<model> or groq/<model> spec (default: $TUTOR_MODEL)",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if tutor_mode() == "teacher":
        log.info("TUTOR_MODE=teacher: no model, every hint is the teacher's own")
        return _run(Tutor(None), drain=args.drain, keep_loaded=None)
    if not args.model.startswith(TUTOR_PROVIDERS):
        log.error("the tutor worker needs --model ollama/<model> or groq/<model>")
        return 1
    try:
        model = make_client(args.model)
    except ModelError as exc:
        log.error("%s", exc)
        return 1
    embedder = make_embedder(DEFAULT_EMBEDDER)
    local = args.model.startswith("ollama/")

    def keep_loaded() -> None:
        if local:
            model.keep_loaded()
        embedder.keep_loaded()

    start = time.perf_counter()
    try:
        keep_loaded()  # loads them now, so the first student doesn't wait for it
    except ModelError as exc:
        log.error("%s\nIs Ollama running, with the models pulled? (docs/tutor.md §4)", exc)
        return 1
    if not local:
        try:
            _check_remote(model)
        except ModelError as exc:
            log.error("%s\nCheck GROQ_API_KEY and the model name (docs/deploy.md §9)", exc)
            return 1
    log.info("%s and %s loaded in %.1f s", model.name, embedder.name, time.perf_counter() - start)
    tutor = Tutor(model, embedder, TutorConfig(model=args.model))
    return _run(tutor, drain=args.drain, keep_loaded=keep_loaded)


def _check_remote(model: ChatClient) -> None:
    """One tiny call (one token), so a wrong key or model name stops the worker at start."""
    model.complete([{"role": "user", "content": "Say ok."}], temperature=0.0, max_tokens=1)


def _run(tutor: Tutor, *, drain: bool, keep_loaded: Callable[[], None] | None) -> int:
    """Answer hint jobs until stopped; returns the exit code."""
    stop = threading.Event()
    install_stop_handlers(stop)
    engine = make_engine()
    log.info("tutor worker started (%s)", engine.url.render_as_string(hide_password=True))
    try:
        stats = run_tutor_worker(engine, tutor, stop, drain=drain, keep_loaded=keep_loaded)
    except WorkerStoppedError as exc:
        log.error("%s", exc)
        return 2
    except OperationalError as exc:
        log.error("cannot reach Postgres. Run `make db-up`. (%s)", exc.orig)
        return 1
    except KeyboardInterrupt:
        log.warning("stopped at once; a hint that was running is retried when its lease ends")
        return 130
    finally:
        engine.dispose()
    log.info(
        "tutor worker stopped: %d done, %d retried, %d failed, %d lost",
        stats.done,
        stats.retry,
        stats.failed,
        stats.lost,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
