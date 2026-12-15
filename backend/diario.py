"""DynamoDB Streams -> S3 (Object Lock). Cada cambio queda en un diario inmutable.

El Grinch puede alterar la tabla, pero no puede borrar ni reescribir este diario:
los objetos estan protegidos con S3 Object Lock y versionado.
"""
import json
import os

import boto3

import firma
from restauracion import des

s3 = boto3.client("s3")


def handler(event, _ctx):
    lote = []
    for r in event["Records"]:
        d = r["dynamodb"]
        nuevo = d.get("NewImage")
        valido = firma.es_valido(des(nuevo)) if nuevo else None
        ev = {
            "ts_ms": int(d["ApproximateCreationDateTime"] * 1000),
            "seq": d["SequenceNumber"],
            "evento": r["eventName"],
            "id": d["Keys"]["id_solicitud"]["S"],
            "nuevo": nuevo,
            "anterior": d.get("OldImage"),
            "firma_valida": valido,
        }
        lote.append(ev)
        if r["eventName"] == "REMOVE" or valido is False:
            print(json.dumps({"ALERTA": "cambio sin firma valida", "evento": ev["evento"], "id": ev["id"]}))
    if not lote:
        return
    clave = "diario/%013d-%s.json" % (min(e["ts_ms"] for e in lote), lote[0]["seq"])
    s3.put_object(Bucket=os.environ["BUCKET_DIARIO"], Key=clave,
                  Body=json.dumps(lote).encode(), ContentType="application/json",
                  ChecksumAlgorithm="SHA256")
    print(json.dumps({"diario": clave, "eventos": len(lote)}))
