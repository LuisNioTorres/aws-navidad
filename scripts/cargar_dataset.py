"""Carga el dataset oficial (CSV) en DynamoDB, firmando cada registro, y guarda la
linea base inmutable en S3 (Object Lock).  Uso: python scripts/cargar_dataset.py [--forzar]"""
import csv
import os
import sys
import time

from _comun import RAIZ, preparar_entorno

preparar_entorno()
import firma  # noqa: E402
import restauracion  # noqa: E402

ruta = os.path.join(RAIZ, "data", "dataset.csv")
filas = list(csv.DictReader(open(ruta, encoding="utf-8-sig")))
tabla = restauracion.tabla()

if restauracion.escanear() and "--forzar" not in sys.argv:
    sys.exit("La tabla ya tiene datos. Usa --forzar para recargar.")

marca = firma.ahora_iso()
items = [firma.sellar({**f, "_actualizado": marca}) for f in filas]
with tabla.batch_writer() as bw:
    for it in items:
        bw.put_item(Item=it)
print("Cargados %d registros firmados en %s" % (len(items), tabla.name))
time.sleep(2)
h = restauracion.guardar_lineabase(restauracion.escanear())
print("Linea base guardada en S3 (Object Lock). Huella SHA-256: %s" % h)
