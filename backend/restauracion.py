"""Maquina del Tiempo + verificacion de integridad.

Estado esperado(T) = linea base (S3, Object Lock) + todos los cambios LEGITIMOS
(firma valida) del diario inmutable en S3 hasta el instante T. Los borrados fisicos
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


def iso_a_ms(iso):
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1000)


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


def eventos(desde_ms, hasta_ms=None, margen_ms=120_000):
    claves, kw = [], {"Bucket": bucket(), "Prefix": "diario/",
                      "StartAfter": "diario/%013d" % max(0, desde_ms - margen_ms)}
    while True:
        r = s3.list_objects_v2(**kw)
        claves += [o["Key"] for o in r.get("Contents", [])]
        if not r.get("IsTruncated"):
            break
        kw["ContinuationToken"] = r["NextContinuationToken"]
    if hasta_ms is not None:
        claves = [c for c in claves if int(c[7:20]) <= hasta_ms]
    with ThreadPoolExecutor(16) as ex:
        lotes = list(ex.map(_leer, claves))
    evs = [e for lote in lotes for e in lote]
    if hasta_ms is not None:
        evs = [e for e in evs if e["ts_ms"] <= hasta_ms]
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
def estado_esperado(hasta_ms=None):
    base_ms, estado = cargar_lineabase()
    for e in eventos(base_ms, hasta_ms):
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


def restaurar(hasta_iso=None):
    """Devuelve la tabla al estado legitimo (opcionalmente al instante T)."""
    hasta_ms = iso_a_ms(hasta_iso) if hasta_iso else None
    esperado = estado_esperado(hasta_ms)
    actual = {i["id_solicitud"]: i for i in escanear()}
    t = tabla()
    restaurados, eliminados, dados_de_baja = [], [], []

    def nueva_version(reg):
        # Volver a un instante pasado es un cambio legitimo nuevo: se re-firma con hora actual
        # para que el diario lo registre y el historial siga siendo coherente.
        reg = {k: v for k, v in reg.items() if k not in ("_firma", "_actualizado")}
        return firma.sellar(reg)

    with t.batch_writer() as bw:
        for id_, esp in esperado.items():
            act = actual.get(id_)
            if act is not None and firma.canonico(act) == firma.canonico(esp) and firma.es_valido(act):
                continue
            if hasta_ms is None:
                # Se respeta una edicion legitima mas reciente aun no registrada en el diario.
                if act is not None and firma.es_valido(act) and act["_actualizado"] > esp["_actualizado"]:
                    continue
                bw.put_item(Item=esp)
            else:
                if act is not None and firma.es_valido(act) and \
                        firma.diferencias(esp, act) == []:
                    continue
                bw.put_item(Item=nueva_version(esp))
            restaurados.append(id_)
        for id_, act in actual.items():
            if id_ in esperado:
                continue
            if firma.es_valido(act):
                if hasta_ms is None or act.get("_eliminado"):
                    continue  # registro legitimo recien creado
                bw.put_item(Item=nueva_version({**act, "_eliminado": True}))
                dados_de_baja.append(id_)
            else:
                bw.delete_item(Key={"id_solicitud": id_})
                eliminados.append(id_)
    return {"restaurados": restaurados, "intrusos_eliminados": eliminados,
            "dados_de_baja": dados_de_baja}
