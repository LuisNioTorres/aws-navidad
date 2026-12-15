"""Estado esperado, verificacion de integridad y restauracion.

Estado esperado = linea base (S3, Object Lock) + todos los cambios LEGITIMOS
(firma valida) del diario inmutable en S3. Los borrados fisicos
nunca son legitimos: en el Polo Norte una baja es logica (_eliminado = true, firmada).
"""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import boto3
from boto3.dynamodb.types import TypeDeserializer

import firma

s3 = boto3.client("s3")
ddb = boto3.resource("dynamodb")
_des = TypeDeserializer()

CLAVE_LINEABASE = "lineabase/actual.json"


def tabla():
    return ddb.Table(os.environ["TABLA"])


def bucket():
    return os.environ["BUCKET_DIARIO"]


def des(imagen):
    if not imagen:
        return None
    return {k: _des.deserialize(v) for k, v in imagen.items()}


def escanear():
    t, items, kw = tabla(), [], {"ConsistentRead": True}
    while True:
        r = t.scan(**kw)
        items += r["Items"]
        if "LastEvaluatedKey" not in r:
            return items
        kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]


# linea base
def guardar_lineabase(items):
    from boto3.dynamodb.types import TypeSerializer
    ser = TypeSerializer()
    cuerpo = {
        "ts_ms": int(datetime.now().timestamp() * 1000),
        "hash": firma.hash_global(items),
        "items": [{k: ser.serialize(v) for k, v in it.items()} for it in items],
    }
    s3.put_object(Bucket=bucket(), Key=CLAVE_LINEABASE, Body=json.dumps(cuerpo).encode(),
                  ContentType="application/json", ChecksumAlgorithm="SHA256")
    return cuerpo["hash"]


def cargar_lineabase():
    cuerpo = json.loads(s3.get_object(Bucket=bucket(), Key=CLAVE_LINEABASE)["Body"].read())
    return cuerpo["ts_ms"], {i["id_solicitud"]: i for i in map(des, cuerpo["items"])}


# diario
def _leer(clave):
    return json.loads(s3.get_object(Bucket=bucket(), Key=clave)["Body"].read())


def eventos(desde_ms, margen_ms=120_000):
    claves, kw = [], {"Bucket": bucket(), "Prefix": "diario/",
                      "StartAfter": "diario/%013d" % max(0, desde_ms - margen_ms)}
    while True:
        r = s3.list_objects_v2(**kw)
        claves += [o["Key"] for o in r.get("Contents", [])]
        if not r.get("IsTruncated"):
            break
        kw["ContinuationToken"] = r["NextContinuationToken"]
    with ThreadPoolExecutor(16) as ex:
        lotes = list(ex.map(_leer, claves))
    evs = [e for lote in lotes for e in lote]
    evs.sort(key=lambda e: (e["ts_ms"], int(e["seq"])))
    return evs


def ultimos_eventos(n=40):
    evs = eventos(int(datetime.now().timestamp() * 1000) - 30 * 60_000, margen_ms=0)
    out = []
    for e in evs[-n:][::-1]:
        nuevo, viejo = des(e.get("nuevo")), des(e.get("anterior"))
        out.append({
            "ts_ms": e["ts_ms"], "evento": e["evento"], "id": e["id"],
            "firma_valida": e.get("firma_valida"),
            "cambios": firma.diferencias(viejo, nuevo) if e["evento"] == "MODIFY" else [],
        })
    return out


# estado esperado
def estado_esperado():
    base_ms, estado = cargar_lineabase()
    for e in eventos(base_ms):
        if e["evento"] == "REMOVE":
            continue  # un borrado fisico nunca es legitimo
        nuevo = des(e.get("nuevo"))
        if not nuevo or not firma.es_valido(nuevo):
            continue  # escritura sin firma valida: sabotaje, se ignora
        previo = estado.get(nuevo["id_solicitud"])
        if previo is None or nuevo["_actualizado"] >= previo["_actualizado"]:
            estado[nuevo["id_solicitud"]] = nuevo
    return estado


def verificar():
    esperado = estado_esperado()
    actual = {i["id_solicitud"]: i for i in escanear()}
    problemas = []
    for id_, act in actual.items():
        esp = esperado.get(id_)
        valido = firma.es_valido(act)
        if esp is None:
            if not valido:
                problemas.append({"id": id_, "tipo": "intruso", "cambios": []})
            continue
        if not valido:
            problemas.append({"id": id_, "tipo": "modificado", "cambios": firma.diferencias(esp, act)})
        elif firma.canonico(esp) != firma.canonico(act) and act["_actualizado"] < esp["_actualizado"]:
            problemas.append({"id": id_, "tipo": "version_antigua", "cambios": firma.diferencias(esp, act)})
    for id_, esp in esperado.items():
        if id_ not in actual:
            problemas.append({"id": id_, "tipo": "eliminado", "cambios": [], "registro": {
                k: firma._norm(esp.get(k)) for k in firma.CAMPOS_NEGOCIO}})
    problemas.sort(key=lambda p: p["id"])
    conteo = {}
    for p in problemas:
        conteo[p["tipo"]] = conteo.get(p["tipo"], 0) + 1
    h_esp = firma.hash_global(list(esperado.values()))
    h_act = firma.hash_global(list(actual.values()))
    return {
        "integro": not problemas and h_esp == h_act,
        "total_esperado": len(esperado), "total_actual": len(actual),
        "conteo": conteo, "problemas": problemas[:200],
        "hash_esperado": h_esp, "hash_actual": h_act,
        "verificado": firma.ahora_iso(),
    }


def restaurar():
    """Devuelve la tabla al estado legitimo. La usa scripts/reset_demo.py."""
    esperado = estado_esperado()
    actual = {i["id_solicitud"]: i for i in escanear()}
    restaurados, eliminados = [], []
    with tabla().batch_writer() as bw:
        for id_, esp in esperado.items():
            act = actual.get(id_)
            if act is not None and firma.es_valido(act):
                # Igual al esperado, o edicion legitima mas reciente aun no registrada en el diario.
                if firma.canonico(act) == firma.canonico(esp) or act["_actualizado"] > esp["_actualizado"]:
                    continue
            bw.put_item(Item=esp)
            restaurados.append(id_)
        for id_, act in actual.items():
            if id_ not in esperado and not firma.es_valido(act):
                bw.delete_item(Key={"id_solicitud": id_})
                eliminados.append(id_)
    return {"restaurados": restaurados, "intrusos_eliminados": eliminados}
