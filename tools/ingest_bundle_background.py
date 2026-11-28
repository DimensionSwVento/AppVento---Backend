"""
Ingesta del bundle por CHUNKS en SEGUNDO PLANO, con estado en BD (`ingest_job`).

Lo lanza `bundle_service.start_background` como subproceso aislado (grupo de
procesos propio) → la ingesta SIGUE aunque el admin cierre la web del PC que la
lanzó. Reutiliza la misma maquinaria que la interfaz: `chunk_plan` → `apply_chunk`
(UPSERT por row-group, memoria acotada) → `finalize` (anclas + versión + REFRESH
de las MV por resolución). Va reportando el progreso al job para que TODOS los
admins vean la barra "actualización en curso"; al terminar marca done/error (lo que
libera el guard de concurrencia).

Uso (interno; no se corre a mano normalmente):
    python -m tools.ingest_bundle_background --job-id <id> <carpeta> [--emplazamiento onshore|offshore]
"""
from __future__ import annotations
import argparse
import sys

from infrastructure.db.session import SessionLocal
from application.services import bundle_service


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingesta del bundle por chunks en 2º plano.")
    parser.add_argument("--job-id", required=True, help="id de la fila ingest_job")
    parser.add_argument("root", help="carpeta del bundle (con los .h3.parquet)")
    parser.add_argument("--emplazamiento", default="onshore", choices=["onshore", "offshore"])
    args = parser.parse_args()

    db = SessionLocal()
    try:
        plan = bundle_service.chunk_plan(db, args.root)
        if "error" in plan:
            bundle_service.job_finish(db, args.job_id, "error", plan["error"])
            print(plan["error"], file=sys.stderr)
            return 2

        chunks = plan.get("chunks", [])
        total = plan.get("total_chunks", len(chunks))
        if not chunks:
            bundle_service.job_finish(db, args.job_id, "error", "sin chunks para ingerir")
            return 3

        done_rows = 0
        for i, ch in enumerate(chunks):
            # Cancelación COOPERATIVA: si lo cancelaron (endpoint), paramos aquí sin
            # finalize. Los lotes ya aplicados quedan (idempotentes).
            if bundle_service.job_is_canceled(db, args.job_id):
                print(f"⊘ Ingesta cancelada en el lote {i + 1}/{total}.", flush=True)
                return 0
            res = bundle_service.apply_chunk(
                db, args.root, ch["file"], ch["row_group"],
                emplazamiento=args.emplazamiento,
            )
            if isinstance(res, dict) and "error" in res:
                msg = f"chunk [{ch['index']}] {ch['file']} rg={ch['row_group']}: {res['error']}"
                bundle_service.job_finish(db, args.job_id, "error", msg)
                print(f"✗ {msg}", file=sys.stderr)
                return 4
            done_rows += ch.get("rows", 0)
            bundle_service.job_update_progress(
                db, args.job_id, done_chunks=i + 1, done_rows=done_rows,
                current_file=ch["file"],
            )
            print(f"  ✓ [{i + 1}/{total}] {ch['file']} rg={ch['row_group']} · {done_rows:,} filas",
                  flush=True)

        fin = bundle_service.finalize(db, args.root, emplazamiento=args.emplazamiento)
        if isinstance(fin, dict) and "error" in fin:
            bundle_service.job_finish(db, args.job_id, "error", f"finalize: {fin['error']}")
            print(f"⚠ finalize falló: {fin['error']}", file=sys.stderr)
            return 5

        bundle_service.job_finish(db, args.job_id, "done")
        print(f"✓ Ingesta en 2º plano completa: {done_rows:,} filas. MVs refrescadas.", flush=True)
        return 0
    except Exception as exc:  # noqa: BLE001 — cualquier fallo debe cerrar el job
        try:
            bundle_service.job_finish(db, args.job_id, "error", str(exc))
        except Exception:  # noqa: BLE001
            pass
        print(f"✗ Falló la ingesta en 2º plano: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
