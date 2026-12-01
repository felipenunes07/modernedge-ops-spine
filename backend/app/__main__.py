"""python -m app run   -> one full pipeline run, writes ./output
python -m app serve -> API for the interface (runs the pipeline first if there is no stored run)"""

import logging
import sys

from .config import Settings


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    s = Settings()
    if cmd == "run":
        from .pipeline import run
        store = None
        if s.database_url:
            from .store import Store
            store = Store(s.database_url)
        res = run(s, store)
        outage = next((r.issue for r in res.exceptions.rows if r.source == "model"), None)
        if outage:
            logging.error("%s: every absence held, nothing written to payroll; rerun when the model is reachable", outage)
        written = sum(1 for x in res.submissions if x.decision == "written")
        held = len(res.submissions) - written
        logging.info("done: %d absences written, %d held, %d exceptions", written, held, len(res.exceptions.rows))
    elif cmd == "serve":
        import uvicorn
        uvicorn.run("app.api:app", host="0.0.0.0", port=8000)
    else:
        raise SystemExit(f"unknown command {cmd}")


if __name__ == "__main__":
    main()
